# Voucher, chi tiết sản phẩm, tìm theo tên và diagram — 22/10/2026

## Thay đổi giao diện

- Voucher: chọn ngày, giờ 00–23 và phút 00–59 riêng; hiển thị rõ giờ Việt Nam UTC+7. Khi sửa giữ nguyên mốc thời gian gốc nếu không đổi ô thời gian, kể cả giây. Khi thay đổi gửi ISO UTC và chặn kết thúc trước hoặc bằng bắt đầu.
- Chi tiết sản phẩm admin: tên, trạng thái, thương hiệu/danh mục, ảnh, mô tả, bảng biến thể/giá/bảo hành, tồn theo chi nhánh và thông số. Metadata nguồn nằm trong mục thu gọn. Không còn in toàn bộ JSON.
- Dữ liệu JSON lồng nhau trong thông số được trích xuất thành danh sách có nhãn ở admin và trang sản phẩm khách hàng. JSON không hợp lệ giữ dạng văn bản; React escape nội dung, không thực thi HTML.
- Form chứng từ/điều chuyển: tìm kho theo tên chi nhánh/kho, tìm sản phẩm theo tên hoặc SKU. Các ô nguồn dữ liệu tương tự trong form admin cũng dùng bộ chọn có tìm kiếm. Có hỗ trợ tên không dấu, bàn phím, bỏ chọn và thông báo không có kết quả. Khi lưu vẫn gửi ID và giữ nguyên kiểm tra quyền backend.
- Danh sách điều chuyển: hiển thị tên kho/chi nhánh, tìm theo kho nguồn/đích, chi nhánh, sản phẩm, SKU hoặc lý do; không mở rộng phạm vi chi nhánh được phép xem. Không nhân bản dòng kết quả khi nhiều sản phẩm cùng khớp.
- Filter thương hiệu: nhập tên hãng và chọn kết quả. Giữ ID trong URL, tải đủ các trang danh sách hãng, giữ các bộ lọc khác và đặt lại trang kết quả khi đổi hãng.

Ảnh trực tiếp trong [screenshots](screenshots/): `voucher-vietnam-time.png`, `product-details-list.png`, `product-details-specifications.png`, `transfer-warehouse-name-search.png`, `transfer-product-name-search.png`, `brand-name-search.png`.

## Class diagram và entity diagram

| Bản    | Tổng thể                                                                                                                   | Nguồn chỉnh sửa                                                     | Phóng to phần bổ sung                                                              |
| ------ | -------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| Class  | [PNG](../../class/class.updated.png), [SVG](../../class/class.updated.svg)                                                 | [draw.io](../../class/class.updated.drawio)                         | [Avatar & feedback](../../class/class.avatar-feedback.png)                         |
| Entity | [PNG](../../Database%20Diagram/Entity%20diagram.updated.png), [SVG](../../Database%20Diagram/Entity%20diagram.updated.svg) | [draw.io](../../Database%20Diagram/Entity%20diagram.updated.drawio) | [Avatar & feedback](../../Database%20Diagram/Entity%20diagram.avatar-feedback.png) |

Mỗi file draw.io có hai trang: tổng thể và phần avatar/feedback riêng. Chỉ có JPG cũ trong repository, vì vậy ảnh gốc được giữ làm nền cố định; **các node và quan hệ bổ sung chỉnh sửa được, phần cũ không tự chuyển thành đối tượng vector**. Không ghi đè hai JPG gốc.

Phần mới lấy tên bảng, kiểu cột, null và unique từ Django models bằng `scripts/export_feedback_diagrams.py`. Các node tham chiếu UserAccount/Product/Order chính là các thực thể cũ, không phải thêm ba bảng mới. Tên bảng thực tế được ghi rõ vì cách đặt tên trong ảnh cũ khác Django.

- UserAccount 1 → 0..1 UserAvatar; avatar có user duy nhất, nội dung ảnh và version UUID.
- Product 1 → nhiều ProductFeedback; UserAccount 1 → nhiều feedback. `kind` phân biệt REVIEW và QUESTION, không tạo hai bảng trùng nhau.
- Feedback liên kết tùy chọn tới Order để xác minh mua hàng. REVIEW cần đơn COMPLETED/PAID, rating 1–5 và review_identity duy nhất theo tài khoản/sản phẩm; QUESTION không có các trường xác minh/rating này.
- FeedbackPhoto, FeedbackReply, FeedbackVote, FeedbackReport nối về feedback. Reply/Vote/Report nối về UserAccount; mỗi người chỉ một vote và một report trên một feedback. Tối đa 5 ảnh/review được ghi là quy tắc dịch vụ, không nhầm thành ràng buộc số dòng SQL.

Các file mới bổ sung đúng phạm vi avatar/feedback; không xem đây là việc đồng bộ lại mọi thực thể lịch sử trong ảnh cũ. Script chỉ đọc metadata, không ghi database.

## Kiểm chứng

- Toàn bộ backend: **237 tests PASS** trên MySQL `test_tech_retail`, tách database ứng dụng. Ba ca mới kiểm tra tìm kiếm điều chuyển, nhãn thân thiện, không trùng kết quả và không vượt quyền chi nhánh.
- Toàn bộ giao diện: **126 Vitest tests PASS**, 19 file; **4 Node tests PASS**. Có ca bộ chọn tên/ID, bàn phím/validation, JSON lồng nhau và nội dung HTML, chuyển giờ UTC+7, giữ mốc giây khi không sửa, chặn ngày kết thúc, form điều chuyển và filter hãng vượt 100 tên.
- Build khách hàng/admin PASS. Django migration drift không có thay đổi; OpenAPI đã sinh lại và validate không cảnh báo. Ruff check backend/scripts PASS; format các file Python của thay đổi này, Prettier các file giao diện thay đổi và kiểm tra whitespace PASS. Một số migration cũ ngoài phạm vi chưa theo Ruff format, không định dạng lại chúng.
- Browser local: xem voucher hiện có, chi tiết sản phẩm thật; tìm `asus` trong form điều chuyển và `thanh xuan` tìm kho Thanh Xuân; chọn Apple ở filter trả 58 sản phẩm với `brand=44`. Đóng form không lưu. Không tạo/sửa voucher, điều chuyển, tồn kho hoặc dữ liệu hồ sơ trong database ứng dụng.
- Đã xem PNG tổng thể và phần bổ sung; kiểm tra XML hai trang/11 quan hệ của từng draw.io, đối chiếu SHA-256 JPG gốc với Git. Chưa mở và thao tác kéo sửa trong ứng dụng draw.io; chưa nghiệm thu thiết bị di động thực tế.

## Xem bản sửa

Backend local đã khởi động lại để nạp API tìm kiếm/nhãn kho. Nếu chạy môi trường khác, khởi động lại Django và hai Vite dev server bằng lệnh đang dùng; không cần migration mới cho các thay đổi trong tài liệu này. Tải lại trang bằng Ctrl+F5. Không cần đăng xuất hay xóa cookie.
