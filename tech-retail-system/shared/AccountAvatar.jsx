import React, { useState } from "react";
import { UserRound } from "lucide-react";
import { apiFileUrl } from "./api";
import "./AccountAvatar.css";

export default function AccountAvatar({ user, large = false, preview }) {
  const src =
    preview ||
    (user?.avatar_version
      ? apiFileUrl(`auth/avatar/?v=${encodeURIComponent(user.avatar_version)}`)
      : "");
  return <AvatarImage key={`${user?.id}:${src}`} src={src} large={large} />;
}
function AvatarImage({ src, large }) {
  const [failed, setFailed] = useState(false);
  return (
    <span className={`account-avatar${large ? " account-avatar-large" : ""}`}>
      {src && !failed ? (
        <img
          src={src}
          alt="Ảnh đại diện của bạn"
          onError={() => setFailed(true)}
        />
      ) : (
        <UserRound size={large ? 52 : 20} aria-hidden="true" />
      )}
    </span>
  );
}
