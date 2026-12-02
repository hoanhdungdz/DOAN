"""Short-lived, server-only OAuth proof for a first TechRetail password."""

from django.utils import timezone

PROOF_KEY = "password_setup_proof"


def mark_oauth_verified(request, user):
    request.session.pop(PROOF_KEY, None)
    if not user.has_usable_password():
        request.session[PROOF_KEY] = {"user": user.pk, "at": timezone.now().timestamp()}


def can_set_password(request, user):
    if request is None or user.has_usable_password():
        return False
    proof = request.session.get(PROOF_KEY)
    if not isinstance(proof, dict) or proof.get("user") != user.pk:
        return False
    at = proof.get("at")
    return isinstance(at, (int, float)) and 0 <= timezone.now().timestamp() - at < 300
