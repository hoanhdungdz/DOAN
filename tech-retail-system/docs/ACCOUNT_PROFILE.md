# Hồ sơ và ảnh đại diện — 21/10/2026

Trang `/profile` theo mẫu đã thống nhất: hồ sơ/ảnh bên trái, tài khoản Google/Facebook và bảo mật bên phải; điện thoại chuyển một cột. Trạng thái liên kết lấy từ phiên thật, không hiển thị dữ liệu mẫu.

## Ảnh đại diện

- Chọn/đổi ảnh JPG, PNG hoặc WEBP, tối đa 5 MB và 16 megapixel. Lưu ngay khi chọn; nút Lưu thông tin chỉ lưu các trường hồ sơ. Có nút Xóa ảnh khi đã có ảnh.
- Pillow kiểm tra định dạng thực, xoay theo EXIF, chuyển ảnh về JPEG vuông 512×512, loại metadata và nền trong suốt. Không lưu ảnh bằng URL do client/provider cung cấp.
- Bảng `accounts_useravatar` có `user_id` duy nhất, `content` và `version`. Quan hệ User 1 — 0..1 UserAvatar; xóa tài khoản sẽ xóa ảnh phụ thuộc. Phiên chỉ trả version, không trả bytes ảnh.
- GET/POST/DELETE `/api/v1/auth/avatar/` luôn dùng tài khoản trong session, không nhận ID tài khoản đích. POST multipart với trường `image`; thao tác ghi có CSRF/throttle. GET chỉ trả ảnh của chính tài khoản đang đăng nhập, không cache và có nosniff. Đây chưa phải API ảnh công khai cho phần đánh giá/hỏi đáp.
- Thanh điều hướng và hồ sơ dùng cùng ảnh; version đổi khi thay ảnh, ảnh tải lỗi dùng biểu tượng mặc định. Đăng xuất/đăng nhập lại giữ ảnh. Google/Facebook đã liên kết dùng cùng User, không lấy ảnh provider ghi đè ảnh đã upload. Hai tài khoản riêng không dùng chung ảnh.

## Mật khẩu

`/profile/change-password` theo mẫu mới: thẻ trắng căn giữa, biểu tượng khóa, mật khẩu hiện tại, mật khẩu mới và nhập lại mật khẩu mới. Mỗi ô có nút hiện/ẩn độc lập; có Lưu mật khẩu và Hủy. Dùng API đổi mật khẩu hiện có; thành công kết thúc phiên, đưa về đăng nhập và hiển thị thông báo. Backend vẫn kiểm tra mật khẩu cũ và độ mạnh mật khẩu mới.

Trang này không gửi email. Tài khoản chỉ dùng Google/Facebook chưa có mật khẩu TechRetail hiển thị Thiết lập mật khẩu với hai ô mật khẩu mới/xác nhận. Không yêu cầu nhập mật khẩu của nhà cung cấp. Nếu chưa xác minh gần đây, người dùng đăng nhập lại bằng tài khoản Google/Facebook đã liên kết rồi trở về đúng trang này; giỏ hàng không bị merge trong lần xác minh đó.

Sau callback OAuth được kiểm chứng, backend lưu bằng chứng trong session gồm User và thời điểm, hiệu lực 5 phút. POST `/api/v1/auth/set-password/` chỉ dành cho tài khoản chưa có mật khẩu, yêu cầu đúng session/bằng chứng còn hạn và CSRF. User được khóa khi ghi để ngăn ghi đè/dùng lặp; thay mật khẩu làm hết hiệu lực các phiên cũ. Không trả bằng chứng/token ra client và không dùng URL `next` hay cờ frontend để tự cấp quyền thiết lập. Session trả `can_set_password` để hiển thị trạng thái; backend luôn kiểm tra lại. Cơ chế này không cần migration mới.

Chức năng Quên mật khẩu ở trang đăng nhập vẫn dùng luồng khôi phục qua email riêng. Nếu `EMAIL_DELIVERY_MODE=console`, email chỉ ghi vào stdout của backend (khi chạy start-local là `.runtime/backend.log`); trang quên mật khẩu nói rõ Chưa gửi email. Không trả token/liên kết trong API để bỏ qua xác minh.

## Xác minh

- 226 Django tests qua trên `test_tech_retail`, gồm 9 ca ảnh đại diện mới; 111 Vitest tests và 4 Node tests qua. Build khách hàng/admin, OpenAPI validate không cảnh báo, migration drift và Ruff qua.
- Kiểm thử ảnh gồm chuẩn hóa/metadata/kích thước, thay ảnh không thêm bản ghi, file sai không làm mất ảnh cũ, chủ sở hữu, CSRF và tách phiên, đăng nhập lại, liên kết và đăng nhập qua bộ xử lý tài khoản chung của Google/Facebook giữ nguyên ảnh.
- 8 kiểm thử UI mới gồm lưu hồ sơ, multipart/preview/refresh, xóa ảnh, file sai, đổi tài khoản khi đang tải, xác nhận mật khẩu và luồng OAuth chưa có mật khẩu.
- Browser xem trang hồ sơ desktop và mobile (chiều rộng DOM thực 375px, không tràn ngang), mở trang thiết lập mật khẩu và quay lại. Không thay ảnh/hồ sơ, đổi mật khẩu hoặc gửi email xác minh trên tài khoản người dùng. Chưa nghiệm thu upload ảnh hay đăng nhập OAuth mới toàn luồng bằng trình duyệt; các thao tác này được kiểm tra bằng database kiểm thử/API giả lập.
- Ảnh: [desktop](screenshots/profile-avatar-desktop.png), [mobile](screenshots/profile-avatar-mobile.png), [thiết lập mật khẩu](screenshots/profile-password-setup.png).

Migration `accounts.0004_useravatar` đã áp dụng và backend local đã khởi động lại. Máy khác cần chạy migration, khởi động lại backend; frontend đang chạy Vite nhận mã mới tự động. Không tạo dữ liệu người dùng mẫu hoặc đổi thông tin hồ sơ đang có.

## Xác minh bản mật khẩu không gửi email — 21/10/2026

- 234 Django tests qua trên `test_tech_retail`, 116 Vitest tests qua; build khách hàng/admin, Ruff, Prettier, OpenAPI validate và migration drift qua. Tám ca backend bổ sung kiểm tra mật khẩu cũ đúng/sai, không bỏ qua mật khẩu đã có, CSRF/tách portal, thời hạn/binding bằng chứng OAuth, mật khẩu yếu, không phải chuỗi, đăng xuất/hết hiệu lực các phiên và chống replay. Các ca callback Google/Facebook kiểm chứng luồng thiết lập tiếp theo trên fixture provider đã xác minh.
- UI kiểm tra ba ô, hiện/ẩn độc lập, xác nhận khớp, không gọi email, tài khoản OAuth chưa xác minh bị chặn, đã xác minh được thiết lập, bằng chứng hết hạn và điều hướng OAuth trở về đúng trang không merge giỏ.
- Browser xem tài khoản hiện tại chưa có mật khẩu: hiển thị nút Google để xác minh cùng hai ô mới/xác nhận, không có nút gửi email. [Ảnh mới](screenshots/password-setup-oauth.png). Không nhập/đổi mật khẩu hoặc đăng nhập provider trên tài khoản thực để kiểm thử.
- File chính cho bản này: `ChangePasswordPage.jsx`, `ProfilePage.css`, `AuthPage.jsx`, `GoogleCompletePage.jsx`, `returnPath.js`, `accounts/passwords.py`, các callback Google/Facebook và AuthView; endpoint cũ change-password vẫn giữ yêu cầu mật khẩu hiện tại.
