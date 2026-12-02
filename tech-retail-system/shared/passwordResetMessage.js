export function passwordResetMessage(result) {
  if (result.delivery_mode === "console")
    return "Chưa gửi email: chức năng gửi email thật chưa được bật trong môi trường này. Liên kết xác minh chỉ được ghi vào log phát triển. Cần cấu hình gửi email để nhận liên kết trong hộp thư.";
  return (
    result.message ||
    "Nếu tài khoản phù hợp, hướng dẫn đặt lại mật khẩu sẽ được gửi qua email."
  );
}
