import React, { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  Camera,
  Upload,
  ShieldCheck,
  LockKeyhole,
  CheckCircle2,
  ArrowRight,
} from "lucide-react";
import { api, errorText } from "../../../shared/api";
import { useSession } from "../../../shared/session";
import { ErrorBox, Field, Loading } from "../../../shared/ui";
import AccountAvatar from "../../../shared/AccountAvatar";
import GoogleSignInButton, {
  googleErrorMessage,
} from "../../../shared/GoogleSignInButton";
import FacebookSignInButton, {
  facebookErrorMessage,
} from "../../../shared/FacebookSignInButton";
import "./ProfilePage.css";

export default function ProfilePage() {
  const { user, loading } = useSession();
  if (loading)
    return (
      <main className="content-width profile-page">
        <Loading />
      </main>
    );
  if (!user)
    return (
      <main className="success panel">
        <h1>Hồ sơ của bạn</h1>
        <Link className="button primary" to="/login?next=%2Fprofile">
          Đăng nhập
        </Link>
      </main>
    );
  return <Profile key={user.id} user={user} />;
}

function Profile({ user }) {
  const [params] = useSearchParams();
  const { refresh } = useSession();
  const [form, setForm] = useState(null),
    [error, setError] = useState(""),
    [message, setMessage] = useState(""),
    [busy, setBusy] = useState(false),
    [avatarBusy, setAvatarBusy] = useState(false),
    [preview, setPreview] = useState("");
  const fileInput = useRef(null),
    live = useRef(true);
  useEffect(() => {
    live.current = true;
    api("auth/profile/")
      .then((data) => {
        if (live.current) setForm(data);
      })
      .catch((e) => {
        if (live.current) setError(errorText(e));
      });
    return () => {
      live.current = false;
    };
  }, []);
  useEffect(
    () => () => {
      if (preview) URL.revokeObjectURL(preview);
    },
    [preview],
  );
  async function changeAvatar(file) {
    if (!file) return;
    setError("");
    setMessage("");
    if (
      file.size > 5 * 1024 * 1024 ||
      !["image/jpeg", "image/png", "image/webp"].includes(file.type)
    ) {
      setError("Chọn ảnh JPG, PNG hoặc WEBP, tối đa 5 MB.");
      return;
    }
    setAvatarBusy(true);
    setPreview(URL.createObjectURL(file));
    const body = new FormData();
    body.append("image", file);
    try {
      await api("auth/avatar/", { method: "POST", body });
      if (live.current) {
        await refresh();
        if (live.current) setMessage("Đã cập nhật ảnh đại diện.");
      }
    } catch (e) {
      if (live.current) setError(errorText(e));
    } finally {
      if (live.current) {
        setAvatarBusy(false);
        setPreview("");
      }
    }
  }
  async function removeAvatar() {
    setAvatarBusy(true);
    setError("");
    setMessage("");
    try {
      await api("auth/avatar/", { method: "DELETE" });
      if (live.current) {
        await refresh();
        if (live.current) setMessage("Đã xóa ảnh đại diện.");
      }
    } catch (e) {
      if (live.current) setError(errorText(e));
    } finally {
      if (live.current) setAvatarBusy(false);
    }
  }
  async function saveProfile(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api("auth/profile/", {
        method: "PATCH",
        body: {
          name: form.name,
          phone: form.phone,
          email: form.email,
          address: form.address,
        },
      });
      if (live.current) setMessage("Đã lưu hồ sơ.");
    } catch (e) {
      if (live.current) setError(errorText(e));
    } finally {
      if (live.current) setBusy(false);
    }
  }
  return (
    <main className="content-width profile-page">
      <header className="profile-heading">
        <span className="eyebrow">TÀI KHOẢN</span>
        <h1>Tài khoản của tôi</h1>
        <p className="subtle">Quản lý hồ sơ và tài khoản liên kết của bạn.</p>
      </header>
      <ErrorBox
        error={
          error ||
          googleErrorMessage(params.get("google_error")) ||
          facebookErrorMessage(params.get("facebook_error"))
        }
      />
      {message && (
        <p className="notice" role="status">
          {message}
        </p>
      )}
      {((params.get("google_linked") === "1" && user.google_linked) ||
        (params.get("facebook_linked") === "1" && user.facebook_linked)) && (
        <p className="notice" role="status">
          Đã liên kết tài khoản. Hồ sơ và lịch sử đơn hàng được giữ nguyên.
        </p>
      )}
      <div className="profile-grid">
        <section className="panel profile-personal">
          <h2>Hồ sơ cá nhân</h2>
          <div className="profile-avatar-section">
            <div className="profile-avatar-wrap">
              <AccountAvatar user={user} large preview={preview} />
              <button
                className="profile-camera"
                type="button"
                aria-label="Chọn ảnh đại diện"
                disabled={avatarBusy}
                onClick={() => fileInput.current?.click()}
              >
                <Camera size={20} />
              </button>
            </div>
            <div className="profile-avatar-copy">
              <h3>Ảnh đại diện</h3>
              <p className="subtle">Thêm ảnh để mọi người dễ nhận ra bạn.</p>
              <div className="profile-avatar-actions">
                <button
                  className="button primary"
                  type="button"
                  disabled={avatarBusy}
                  onClick={() => fileInput.current?.click()}
                >
                  <Upload size={18} />
                  {avatarBusy
                    ? "Đang cập nhật…"
                    : user.avatar_version
                      ? "Đổi ảnh"
                      : "Chọn ảnh"}
                </button>
                {user.avatar_version && (
                  <button
                    className="text-button"
                    type="button"
                    disabled={avatarBusy}
                    onClick={removeAvatar}
                  >
                    Xóa ảnh
                  </button>
                )}
              </div>
              <p className="fine">JPG, PNG hoặc WEBP · Tối đa 5 MB</p>
              <p className="fine">Ảnh được lưu ngay sau khi tải lên.</p>
              <input
                ref={fileInput}
                type="file"
                className="profile-file-input"
                aria-label="Tải ảnh đại diện"
                accept="image/jpeg,image/png,image/webp"
                disabled={avatarBusy}
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = "";
                  changeAvatar(file);
                }}
              />
            </div>
          </div>
          {form ? (
            <form className="profile-form" onSubmit={saveProfile}>
              {[
                ["name", "Họ và tên", "Nhập họ và tên"],
                ["phone", "Điện thoại", "Nhập số điện thoại"],
                ["email", "Email liên hệ", "Nhập email liên hệ"],
                ["address", "Địa chỉ", "Nhập địa chỉ"],
              ].map(([key, label, placeholder]) => (
                <Field key={key} label={label}>
                  <input
                    required={key === "name"}
                    maxLength={
                      key === "address"
                        ? 500
                        : key === "phone"
                          ? 30
                          : key === "email"
                            ? 254
                            : 150
                    }
                    type={
                      key === "email"
                        ? "email"
                        : key === "phone"
                          ? "tel"
                          : "text"
                    }
                    placeholder={placeholder}
                    value={form[key] || ""}
                    onChange={(e) =>
                      setForm({ ...form, [key]: e.target.value })
                    }
                  />
                </Field>
              ))}
              <button className="button primary" disabled={busy}>
                {busy ? "Đang lưu…" : "Lưu thông tin"}
              </button>
            </form>
          ) : (
            !error && <Loading />
          )}
        </section>
        <aside className="profile-sidebar">
          <section className="panel">
            <h2>Tài khoản liên kết</h2>
            <Provider provider="Google" linked={user.google_linked}>
              <GoogleSignInButton linkAccount />
            </Provider>
            <Provider provider="Facebook" linked={user.facebook_linked}>
              <FacebookSignInButton linkAccount />
            </Provider>
            <div className="profile-link-notice">
              <ShieldCheck size={25} />
              <p>
                Ảnh đại diện được giữ nguyên khi đăng nhập bằng Google hoặc
                Facebook đã liên kết.
              </p>
            </div>
          </section>
          <section className="panel profile-security">
            <h2>Bảo mật tài khoản</h2>
            <p className="subtle">
              {user.has_password === false
                ? "Thiết lập mật khẩu riêng để đăng nhập bằng email."
                : "Cập nhật mật khẩu để bảo vệ tài khoản."}
            </p>
            <Link className="button" to="/profile/change-password">
              <LockKeyhole size={18} />
              {user.has_password === false
                ? "Thiết lập mật khẩu"
                : "Đổi mật khẩu"}
            </Link>
          </section>
          <Link className="profile-orders-link" to="/orders">
            Lịch sử đơn hàng <ArrowRight size={17} />
          </Link>
        </aside>
      </div>
    </main>
  );
}

function Provider({ provider, linked, children }) {
  return (
    <div className="profile-provider">
      <div className="profile-provider-row">
        <span
          className={`profile-provider-icon ${provider.toLowerCase()}`}
          aria-hidden="true"
        >
          {provider === "Google" ? "G" : "f"}
        </span>
        <strong>{provider}</strong>
        <span className={`profile-link-status${linked ? " linked" : ""}`}>
          {linked && <CheckCircle2 size={14} />}
          {linked ? "Đã liên kết" : "Chưa liên kết"}
        </span>
      </div>
      {!linked && (
        <div className="profile-provider-connect">
          {children}
          <p className="fine">
            Liên kết để đăng nhập vào cùng tài khoản TechRetail.
          </p>
        </div>
      )}
    </div>
  );
}
