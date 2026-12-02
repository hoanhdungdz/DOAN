import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Routes, Route } from "react-router-dom";
import { beforeEach, afterEach, expect, test, vi } from "vitest";
import ProfilePage from "../fe/src/pages/ProfilePage";
import ChangePasswordPage from "../fe/src/pages/ChangePasswordPage";
import AuthPage from "./AuthPage";
import { api } from "./api";

const state = vi.hoisted(() => ({ session: {} }));
vi.mock("./session", () => ({ useSession: () => state.session }));
vi.mock("./api", async (original) => ({ ...(await original()), api: vi.fn() }));
vi.mock("./GoogleSignInButton", () => ({
  default: () => <button>Liên kết tài khoản Google</button>,
  googleErrorMessage: () => "",
}));
vi.mock("./FacebookSignInButton", () => ({
  default: () => <button>Liên kết tài khoản Facebook</button>,
  facebookErrorMessage: () => "",
}));
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, container;
const profile = {
  name: "Khách thử",
  phone: "0900000000",
  email: "contact@test.invalid",
  address: "Địa chỉ thử",
};
beforeEach(() => {
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  api.mockReset();
  api.mockResolvedValue(profile);
  state.session = {
    user: {
      id: 1,
      email: "login@test.invalid",
      has_password: true,
      avatar_version: null,
      google_linked: true,
      facebook_linked: false,
    },
    loading: false,
    refresh: vi.fn().mockResolvedValue(undefined),
  };
  vi.stubGlobal(
    "URL",
    Object.assign(URL, {
      createObjectURL: vi.fn(() => "blob:portrait"),
      revokeObjectURL: vi.fn(),
    }),
  );
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});
async function render(path = "/profile") {
  await act(async () =>
    root.render(
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/profile" element={<ProfilePage />} />
          <Route
            path="/profile/change-password"
            element={<ChangePasswordPage />}
          />
          <Route path="/login" element={<p>Đăng nhập lại</p>} />
          <Route
            path="/forgot-password"
            element={<AuthPage mode="forgot-password" />}
          />
        </Routes>
      </MemoryRouter>,
    ),
  );
}
async function pick(file) {
  const input = container.querySelector('input[type="file"]');
  Object.defineProperty(input, "files", { value: [file], configurable: true });
  await act(async () =>
    input.dispatchEvent(new Event("change", { bubbles: true })),
  );
}
async function fillPasswords(values) {
  for (const [index, value] of values.entries()) {
    const input = container.querySelectorAll('input[type="password"]')[index];
    await act(async () => {
      Object.getOwnPropertyDescriptor(
        HTMLInputElement.prototype,
        "value",
      ).set.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  }
}
async function submit() {
  await act(async () =>
    container
      .querySelector("form")
      .dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })),
  );
}

test("profile follows mockup with real link states and password on a separate route", async () => {
  await render();
  expect(container.textContent).toContain("Tài khoản của tôi");
  expect(container.textContent).toContain("Đã liên kết");
  expect(container.textContent).toContain("Liên kết tài khoản Facebook");
  expect(container.textContent).not.toContain("Liên kết tài khoản Google");
  expect(container.querySelector('input[type="password"]')).toBeNull();
  expect(
    container.querySelector('a[href="/profile/change-password"]'),
  ).not.toBeNull();
  await submit();
  expect(api).toHaveBeenLastCalledWith("auth/profile/", {
    method: "PATCH",
    body: profile,
  });
  expect(container.textContent).toContain("Đã lưu hồ sơ");
});
test("upload uses multipart and refreshes stored account avatar without changing profile fields", async () => {
  await render();
  const file = new File(["image"], "portrait.png", { type: "image/png" });
  await pick(file);
  const call = api.mock.calls.find(
    ([path, options]) => path === "auth/avatar/" && options.method === "POST",
  );
  expect(call[1].body).toBeInstanceOf(FormData);
  expect(call[1].body.get("image")).toBe(file);
  expect(state.session.refresh).toHaveBeenCalledTimes(1);
  expect(container.textContent).toContain("Đã cập nhật ảnh đại diện");
  expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:portrait");
  expect(container.querySelector('input[type="email"]').value).toBe(
    profile.email,
  );
});
test("invalid and oversize images are rejected before a write", async () => {
  await render();
  for (const file of [
    new File(["svg"], "bad.svg", { type: "image/svg+xml" }),
    new File([new Uint8Array(5 * 1024 * 1024 + 1)], "large.jpg", {
      type: "image/jpeg",
    }),
  ])
    await pick(file);
  expect(api.mock.calls.some(([path]) => path === "auth/avatar/")).toBe(false);
  expect(container.textContent).toContain("tối đa 5 MB");
});
test("existing avatar supports delete and upload errors retain the original avatar", async () => {
  state.session.user.avatar_version = "old-version";
  await render();
  api.mockRejectedValueOnce(new Error("Ảnh không hợp lệ"));
  await pick(new File(["bad"], "bad.png", { type: "image/png" }));
  expect(container.querySelector("img").getAttribute("src")).toContain(
    "old-version",
  );
  expect(container.textContent).toContain("Ảnh không hợp lệ");
  expect(state.session.refresh).not.toHaveBeenCalled();
  api.mockResolvedValueOnce({ user: { avatar_version: null } });
  await act(async () =>
    [...container.querySelectorAll("button")]
      .find((b) => b.textContent === "Xóa ảnh")
      .click(),
  );
  expect(api).toHaveBeenLastCalledWith("auth/avatar/", { method: "DELETE" });
  expect(state.session.refresh).toHaveBeenCalledTimes(1);
});
test("switching accounts discards pending profile responses and avatar", async () => {
  let finish;
  api.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await render();
  state.session.user = { id: 2, has_password: true };
  api.mockResolvedValue({ ...profile, name: "Khách khác" });
  await render();
  await act(async () => finish({ ...profile, name: "Tên cũ riêng tư" }));
  expect(container.querySelector('input[type="text"]').value).toBe(
    "Khách khác",
  );
  expect(container.textContent).not.toContain("Tên cũ riêng tư");
});
test("password form checks confirmation then sends current password and logs back in", async () => {
  await render("/profile/change-password");
  await fillPasswords(["old-password", "New-safe-password!", "mismatch"]);
  await submit();
  expect(api).not.toHaveBeenCalled();
  expect(container.textContent).toContain("không khớp");
  await fillPasswords([
    "old-password",
    "New-safe-password!",
    "New-safe-password!",
  ]);
  await submit();
  expect(api).toHaveBeenCalledWith("auth/change-password/", {
    method: "POST",
    body: { current_password: "old-password", password: "New-safe-password!" },
  });
  expect(state.session.refresh).toHaveBeenCalled();
  expect(container.textContent).toContain("Đăng nhập lại");
});
test("password failure stays on form and preserves authenticated session", async () => {
  await render("/profile/change-password");
  await fillPasswords(["wrong", "New-safe-password!", "New-safe-password!"]);
  api.mockRejectedValueOnce(new Error("Mật khẩu hiện tại không đúng."));
  await submit();
  expect(container.textContent).toContain("Mật khẩu hiện tại không đúng");
  expect(state.session.refresh).not.toHaveBeenCalled();
});
test("password fields reveal independently and cancel returns to profile without an API mutation", async () => {
  await render("/profile/change-password");
  const toggle = container.querySelector(
    'button[aria-label="Hiện mật khẩu hiện tại"]',
  );
  await act(async () => toggle.click());
  expect(
    container.querySelector('input[autocomplete="current-password"]').type,
  ).toBe("text");
  expect(
    container.querySelector('input[autocomplete="new-password"]').type,
  ).toBe("password");
  expect(toggle.getAttribute("aria-pressed")).toBe("true");
  expect(
    container.querySelector("a.password-cancel").getAttribute("href"),
  ).toBe("/profile");
  expect(api).not.toHaveBeenCalled();
});
test("passwordless account without recent verification cannot submit and never requests email", async () => {
  state.session.user.has_password = false;
  await render("/profile/change-password");
  expect(container.textContent).toContain("Thiết lập mật khẩu");
  expect(
    container.querySelector('input[autocomplete="current-password"]'),
  ).toBeNull();
  expect(
    container.querySelector('button[type="submit"]') ||
      container.querySelector("form button.primary"),
  ).not.toBeNull();
  expect(container.querySelector("form button.primary").disabled).toBe(true);
  await submit();
  expect(api).not.toHaveBeenCalled();
  expect(container.textContent).not.toContain("Gửi liên kết");
  expect(container.textContent).toContain("Đăng nhập lại");
});
test("recently verified passwordless account sets its first password without old password or email", async () => {
  state.session.user = {
    ...state.session.user,
    has_password: false,
    can_set_password: true,
  };
  await render("/profile/change-password");
  await fillPasswords(["New-safe-password!", "New-safe-password!"]);
  await submit();
  expect(api).toHaveBeenCalledWith("auth/set-password/", {
    method: "POST",
    body: { password: "New-safe-password!" },
  });
  expect(
    api.mock.calls.some(([path]) => path === "auth/forgot-password/"),
  ).toBe(false);
  expect(container.textContent).toContain("Đăng nhập lại");
});
test("expired OAuth verification refreshes session and does not navigate on failure", async () => {
  state.session.user = {
    ...state.session.user,
    has_password: false,
    can_set_password: true,
  };
  await render("/profile/change-password");
  await fillPasswords(["New-safe-password!", "New-safe-password!"]);
  api.mockRejectedValueOnce(
    Object.assign(new Error("Vui lòng xác minh lại"), {
      code: "OAUTH_REAUTH_REQUIRED",
    }),
  );
  await submit();
  expect(state.session.refresh).toHaveBeenCalledTimes(1);
  expect(container.textContent).toContain("Vui lòng xác minh lại");
});

test("public forgot password also distinguishes console delivery from real email", async () => {
  state.session.user = null;
  await render("/forgot-password");
  api.mockResolvedValueOnce({
    message: "Nếu tài khoản phù hợp, hướng dẫn sẽ được gửi qua email.",
    delivery_mode: "console",
  });
  await submit();
  expect(api).toHaveBeenLastCalledWith(
    "auth/forgot-password/",
    expect.objectContaining({ method: "POST" }),
  );
  expect(container.textContent).toContain("Chưa gửi email");
  expect(container.textContent).not.toContain("Nếu tài khoản phù hợp");
});
