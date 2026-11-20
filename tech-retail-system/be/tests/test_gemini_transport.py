import time
from threading import BoundedSemaphore, Event
from unittest.mock import Mock, patch

import requests
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.ai_consultation.provider import GeminiProvider
from common.errors import BusinessError


@override_settings(GEMINI_ENABLED=True, GEMINI_API_KEY="private-test-key")
class GeminiTransportTests(SimpleTestCase):
    def setUp(self):
        key = "ai:generation-cooldown:primary"
        cache.delete(key)
        self.addCleanup(cache.delete, key)

    def test_interactive_embedding_has_one_attempt_and_three_second_budget(self):
        with (
            patch(
                "apps.ai_consultation.provider.requests.post", side_effect=requests.ReadTimeout()
            ) as post,
            self.assertLogs("tech_retail.ai", level="WARNING"),
            self.assertRaises(BusinessError),
        ):
            GeminiProvider(deadline=float("inf")).embed(["laptop"], query=True)
        post.assert_called_once()
        self.assertLessEqual(post.call_args.kwargs["timeout"].total, 3)

    def response(self, status=200):
        response = Mock(status_code=status, content=b"{}")
        response.json.return_value = {"ok": True}
        return response

    def test_blocked_embedding_holds_its_slot_and_new_web_calls_do_not_queue(self):
        unblock, closed = Event(), Event()
        response = self.response()
        response.close.side_effect = closed.set

        def blocked(*args, **kwargs):
            unblock.wait(8)
            return response

        with (
            patch("apps.ai_consultation.provider._interactive_slots", BoundedSemaphore(1)),
            patch("apps.ai_consultation.provider.requests.post", side_effect=blocked) as post,
        ):
            try:
                with self.assertRaises(BusinessError):
                    GeminiProvider(deadline=time.monotonic() + 1.4).embed(["laptop"], query=True)
                start = time.monotonic()
                with self.assertRaises(BusinessError):
                    GeminiProvider(deadline=start + 4).consult("laptop", {})
                self.assertLess(time.monotonic() - start, 1)
                post.assert_called_once()
            finally:
                unblock.set()
                self.assertTrue(closed.wait(2))

    def request(self):
        return GeminiProvider()._post("test-model", "generateContent", {"private": "prompt"})

    def answer_response(self):
        success = self.response()
        success.json.return_value = {
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {
                        "parts": [{"text": '{"answer":"ok","variant_ids":[],"source_ids":[]}'}]
                    },
                }
            ]
        }
        return success

    @override_settings(GEMINI_MODEL="primary", GEMINI_FALLBACK_MODEL="backup")
    def test_generation_switches_on_first_503_and_temporarily_prefers_backup(self):
        success = self.answer_response()
        with (
            patch(
                "apps.ai_consultation.provider.requests.post",
                side_effect=[self.response(503), success, self.answer_response()],
            ) as post,
            patch("apps.ai_consultation.provider.time.sleep") as sleep,
            self.assertLogs("tech_retail.ai", level="WARNING"),
        ):
            result = GeminiProvider().consult("question", {})
            GeminiProvider().consult("other question", {})
        self.assertEqual(result["answer"], "ok")
        self.assertEqual(post.call_count, 3)
        self.assertIn("/primary:", post.call_args_list[0].args[0])
        self.assertIn("/backup:", post.call_args_list[1].args[0])
        self.assertIn("/backup:", post.call_args.args[0])
        self.assertEqual(
            post.call_args_list[0].kwargs["json"], post.call_args_list[1].kwargs["json"]
        )
        sleep.assert_not_called()

    def test_timeout_after_headers_is_reported_as_body_failure(self):
        response = self.response()
        response.json.side_effect = requests.ConnectionError("private response")
        with (
            patch("apps.ai_consultation.provider.requests.post", return_value=response),
            self.assertLogs("tech_retail.ai", level="WARNING") as logs,
            self.assertRaises(BusinessError),
        ):
            GeminiProvider()._post("test-model", "generateContent", {}, attempts=1)
        self.assertIn("phase=body", logs.output[0])
        self.assertNotIn("private response", logs.output[0])

    @override_settings(GEMINI_MODEL="primary", GEMINI_FALLBACK_MODEL="backup")
    def test_backup_failure_does_not_reopen_primary_during_cooldown(self):
        cache.set("ai:generation-cooldown:primary", True, timeout=60)
        with (
            patch(
                "apps.ai_consultation.provider.requests.post",
                return_value=self.response(503),
            ) as post,
            patch("apps.ai_consultation.provider.time.sleep"),
            self.assertLogs("tech_retail.ai", level="WARNING"),
            self.assertRaises(BusinessError),
        ):
            GeminiProvider().consult("question", {})
        self.assertTrue(post.call_args_list)
        self.assertTrue(all("/backup:" in call.args[0] for call in post.call_args_list))

    @override_settings(GEMINI_MODEL="primary", GEMINI_FALLBACK_MODEL="backup")
    def test_generation_does_not_switch_on_quota_or_bad_credentials(self):
        for status in (403, 429):
            with (
                self.subTest(status=status),
                patch(
                    "apps.ai_consultation.provider.requests.post",
                    return_value=self.response(status),
                ) as post,
                self.assertLogs("tech_retail.ai", level="WARNING"),
                self.assertRaises(BusinessError),
            ):
                GeminiProvider().consult("question", {})
            post.assert_called_once()

    @override_settings(
        GEMINI_MODEL="primary",
        GEMINI_FALLBACK_MODEL="backup",
        GEMINI_REQUEST_BUDGET_SECONDS=30,
        GEMINI_MODEL_TIMEOUT_SECONDS=12,
    )
    def test_cooldown_gives_backup_the_remaining_request_budget(self):
        cache.set("ai:generation-cooldown:primary", True, timeout=60)
        with (
            patch("apps.ai_consultation.provider.time.monotonic", return_value=100),
            patch.object(
                GeminiProvider, "_post", return_value=self.answer_response().json()
            ) as post,
        ):
            GeminiProvider(deadline=130).consult("question", {})
        self.assertEqual(post.call_args.args[0], "backup")
        self.assertEqual(post.call_args.kwargs["deadline"], 130)

    @override_settings(
        GEMINI_MODEL="primary",
        GEMINI_FALLBACK_MODEL="backup",
        GEMINI_REQUEST_BUDGET_SECONDS=30,
        GEMINI_MODEL_TIMEOUT_SECONDS=12,
    )
    def test_slow_primary_and_backup_are_bounded_by_same_deadline(self):
        now = [100.0]

        def slow_post(*args, **kwargs):
            now[0] += kwargs["timeout"].total
            raise requests.ReadTimeout()

        with (
            patch("apps.ai_consultation.provider.time.monotonic", side_effect=lambda: now[0]),
            patch("apps.ai_consultation.provider.requests.post", side_effect=slow_post) as post,
            patch("apps.ai_consultation.provider.time.sleep") as sleep,
            self.assertLogs("tech_retail.ai", level="WARNING"),
            self.assertRaises(BusinessError) as error,
        ):
            GeminiProvider(deadline=130).consult("question", {})
        self.assertEqual(error.exception.detail.code, "AI_PROVIDER_UNAVAILABLE")
        self.assertEqual(post.call_count, 2)
        self.assertEqual([c.kwargs["timeout"].total for c in post.call_args_list], [12, 18])
        self.assertEqual(now[0], 130)
        sleep.assert_not_called()

    @override_settings(GEMINI_MODEL="primary", GEMINI_FALLBACK_MODEL="backup")
    def test_exhausted_shared_deadline_stops_all_provider_calls(self):
        with (
            patch("apps.ai_consultation.provider.time.monotonic", return_value=100),
            patch("apps.ai_consultation.provider.requests.post") as post,
            self.assertRaises(BusinessError),
        ):
            GeminiProvider(deadline=99).consult("question", {})
        post.assert_not_called()

    @override_settings(GEMINI_MODEL="primary", GEMINI_FALLBACK_MODEL="backup")
    def test_no_fallback_when_primary_consumes_shared_deadline(self):
        now = [0]

        def expired(*args, **kwargs):
            now[0] = 31
            error = BusinessError("unavailable", "AI_PROVIDER_UNAVAILABLE", 503)
            error.retryable = True
            raise error

        with (
            patch("apps.ai_consultation.provider.time.monotonic", side_effect=lambda: now[0]),
            patch.object(GeminiProvider, "_post", side_effect=expired) as post,
            self.assertRaises(BusinessError),
        ):
            GeminiProvider(deadline=30).consult("question", {})
        post.assert_called_once()

    def test_recovers_from_timeout_then_503_without_discarding_payload(self):
        unavailable, success = self.response(503), self.response()
        with (
            patch(
                "apps.ai_consultation.provider.requests.post",
                side_effect=[
                    requests.ReadTimeout("private-test-key private prompt"),
                    unavailable,
                    success,
                ],
            ) as post,
            patch("apps.ai_consultation.provider.time.sleep") as sleep,
            self.assertLogs("tech_retail.ai", level="WARNING") as logs,
        ):
            self.assertEqual(self.request(), {"ok": True})
        self.assertEqual(post.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1, 2])
        self.assertEqual(post.call_args_list[0].args, post.call_args_list[1].args)
        self.assertEqual(
            post.call_args_list[0].kwargs["json"], post.call_args_list[1].kwargs["json"]
        )
        self.assertLessEqual(
            post.call_args_list[1].kwargs["timeout"].total,
            post.call_args_list[0].kwargs["timeout"].total,
        )
        self.assertIn("ReadTimeout", " ".join(logs.output))
        self.assertNotIn("private-test-key", " ".join(logs.output))
        self.assertNotIn("private prompt", " ".join(logs.output))
        unavailable.close.assert_called_once()
        success.close.assert_called_once()

    def test_repeated_network_failure_stops_after_three_attempts(self):
        with (
            patch(
                "apps.ai_consultation.provider.requests.post",
                side_effect=requests.ConnectionError("sensitive URL"),
            ) as post,
            patch("apps.ai_consultation.provider.time.sleep"),
            self.assertLogs("tech_retail.ai", level="WARNING") as logs,
            self.assertRaises(BusinessError) as error,
        ):
            self.request()
        self.assertEqual(post.call_count, 3)
        self.assertEqual(error.exception.detail.code, "AI_PROVIDER_UNAVAILABLE")
        self.assertNotIn("sensitive URL", " ".join(logs.output))

    def test_quota_and_non_transient_errors_are_not_retried(self):
        for status in (400, 401, 403, 404, 429, 302):
            with (
                self.subTest(status=status),
                patch(
                    "apps.ai_consultation.provider.requests.post",
                    return_value=self.response(status),
                ) as post,
                patch("apps.ai_consultation.provider.time.sleep") as sleep,
                self.assertLogs("tech_retail.ai", level="WARNING"),
                self.assertRaises(BusinessError) as error,
            ):
                self.request()
            post.assert_called_once()
            sleep.assert_not_called()
            self.assertEqual(
                error.exception.detail.code,
                "AI_QUOTA_EXCEEDED" if status == 429 else "AI_PROVIDER_UNAVAILABLE",
            )

    def test_certificate_error_is_logged_without_retrying(self):
        with (
            patch(
                "apps.ai_consultation.provider.requests.post",
                side_effect=requests.exceptions.SSLError("private certificate"),
            ) as post,
            patch("apps.ai_consultation.provider.time.sleep") as sleep,
            self.assertLogs("tech_retail.ai", level="WARNING") as logs,
            self.assertRaises(BusinessError),
        ):
            self.request()
        post.assert_called_once()
        sleep.assert_not_called()
        self.assertIn("SSLError", " ".join(logs.output))
        self.assertNotIn("private certificate", " ".join(logs.output))

    def test_time_budget_prevents_more_requests(self):
        with (
            patch("apps.ai_consultation.provider.time.monotonic", side_effect=[0, 0, 60, 60]),
            patch(
                "apps.ai_consultation.provider.requests.post", side_effect=requests.ReadTimeout()
            ) as post,
            patch("apps.ai_consultation.provider.time.sleep") as sleep,
            self.assertLogs("tech_retail.ai", level="WARNING"),
            self.assertRaises(BusinessError),
        ):
            self.request()
        post.assert_called_once()
        sleep.assert_not_called()
