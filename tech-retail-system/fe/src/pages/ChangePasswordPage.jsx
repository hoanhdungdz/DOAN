import React, { useEffect, useRef, useState, useId } from "react";
import { Link, useNavigate } from "react-router-dom";
import { LockKeyhole, ShieldCheck, Eye, EyeOff } from "lucide-react";
import { useSession } from "../../../shared/session";
import { api, errorText } from "../../../shared/api";
import { ErrorBox } from "../../../shared/ui";
import GoogleSignInButton from "../../../shared/GoogleSignInButton";
import FacebookSignInButton from "../../../shared/FacebookSignInButton";
import "./ProfilePage.css";

export default function ChangePasswordPage() {
  const { user, refresh } = useSession();
  return (
    <PasswordForm key={user?.id || "anonymous"} user={user} refresh={refresh} />
  );
}

function PasswordForm({ user, refresh }) {
  const navigate = useNavigate(),
    live = useRef(true);
  const [form, setForm] = useState({
      current_password: "",
      password: "",
      confirmation: "",
    }),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const socialOnly = user?.has_password === false;
  const ready = !socialOnly || user.can_set_password === true;
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);

  async function submit(event) {
    event.preventDefault();
    if (busy || !ready) return;
    setError("");
    if (form.password !== form.confirmation) {
      setError("Mật khẩu nhập lại không khớp.");
      return;
    }
    setBusy(true);
    try {
      await api(socialOnly ? "auth/set-password/" : "auth/change-password/", {
        method: "POST",
        body: socialOnly
          ? { password: form.password }
          : {
              current_password: form.current_password,
              password: form.password,
            },
      });
      if (!live.current) return;
      navigate("/login", {
        replace: true,
        state: {
          notice: socialOnly
            ? "Đã thiết lập mật khẩu. Vui lòng đăng nhập lại."
            : "Đã đổi mật khẩu. Vui lòng đăng nhập lại.",
        },
      });
      await refresh();
    } catch (e) {
      if (live.current) {
        setError(errorText(e));
        if (e.code === "OAUTH_REAUTH_REQUIRED") await refresh();
      }
    } finally {
      if (live.current) setBusy(false);
    }
  }

  return (
    <main className="password-page">
      <Link className="back-link" to="/profile">
        ← Quay lại hồ sơ
      </Link>
      <section className="panel password-card">
        <header className="password-heading">
          <span className="password-lock">
            <LockKeyhole size={32} strokeWidth={1.7} />
          </span>
          <h1>{socialOnly ? "Thiết lập mật khẩu" : "Đổi mật khẩu"}</h1>
          <p className="subtle">
            Cập nhật mật khẩu để bảo vệ tài khoản của bạn.
          </p>
        </header>
        {socialOnly && (
          <div className="password-setup-note">
            <p>
              Tài khoản này chưa có mật khẩu TechRetail nên không cần nhập mật
              khẩu cũ. Không dùng mật khẩu Google hoặc Facebook tại đây.
            </p>
            {!ready ? (
              <>
                <p>
                  Đăng nhập lại bằng tài khoản đã liên kết để xác minh trước khi
                  thiết lập mật khẩu.
                </p>
                <div className="password-provider-actions">
                  {user.google_linked && (
                    <GoogleSignInButton next="/profile/change-password" />
                  )}
                  {user.facebook_linked && (
                    <FacebookSignInButton next="/profile/change-password" />
                  )}
                </div>
              </>
            ) : (
              <p className="password-verified">
                <ShieldCheck size={18} />
                Đã xác minh tài khoản. Bạn có thể thiết lập mật khẩu mới.
              </p>
            )}
          </div>
        )}
        <ErrorBox error={error} />
        <form onSubmit={submit}>
          {!socialOnly && (
            <PasswordField
              label="Mật khẩu hiện tại"
              placeholder="Nhập mật khẩu hiện tại"
              current
              value={form.current_password}
              disabled={busy}
              onChange={(value) =>
                setForm((previous) => ({
                  ...previous,
                  current_password: value,
                }))
              }
            />
          )}
          <PasswordField
            label="Mật khẩu mới"
            placeholder="Nhập mật khẩu mới"
            hint="Sử dụng ít nhất 8 ký tự; nên kết hợp chữ và số."
            value={form.password}
            disabled={busy || !ready}
            onChange={(value) =>
              setForm((previous) => ({ ...previous, password: value }))
            }
          />
          <PasswordField
            label="Nhập lại mật khẩu mới"
            placeholder="Nhập lại mật khẩu mới"
            value={form.confirmation}
            disabled={busy || !ready}
            onChange={(value) =>
              setForm((previous) => ({ ...previous, confirmation: value }))
            }
          />
          <div className="password-session-note">
            <ShieldCheck size={24} />
            <p>Sau khi đổi mật khẩu, bạn sẽ cần đăng nhập lại.</p>
          </div>
          <div className="password-actions">
            <button className="button primary" disabled={busy || !ready}>
              <LockKeyhole size={18} />
              {busy ? "Đang lưu…" : "Lưu mật khẩu"}
            </button>
            <Link className="button password-cancel" to="/profile">
              Hủy
            </Link>
          </div>
        </form>
      </section>
    </main>
  );
}

function PasswordField({
  label,
  placeholder,
  value,
  onChange,
  current,
  hint,
  disabled,
}) {
  const [visible, setVisible] = useState(false),
    id = useId();
  return (
    <div className="field password-field">
      <label htmlFor={id}>{label}</label>
      <div className="password-input-wrap">
        <input
          id={id}
          type={visible ? "text" : "password"}
          required
          minLength={current ? undefined : 8}
          maxLength={128}
          autoComplete={current ? "current-password" : "new-password"}
          placeholder={placeholder}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          disabled={disabled}
          aria-describedby={hint ? `${id}-hint` : undefined}
        />
        <button
          type="button"
          className="password-visibility"
          aria-label={`${visible ? "Ẩn" : "Hiện"} ${label.toLowerCase()}`}
          aria-pressed={visible}
          onClick={() => setVisible(!visible)}
          disabled={disabled}
        >
          {visible ? <Eye size={20} /> : <EyeOff size={20} />}
        </button>
      </div>
      {hint && (
        <p id={`${id}-hint`} className="fine">
          {hint}
        </p>
      )}
    </div>
  );
}
