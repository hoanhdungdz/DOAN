# Biên bản rà soát đồ án Tech Retail

## Lần rà ngày 30/11/2026

Đồ án xây dựng hệ thống quản lý chuỗi bán lẻ công nghệ, ngôn ngữ tiếng Việt. Áp dụng năm tiêu chí của [Bachelor Thesis Skills](https://github.com/hungdn1701/bachelor-thesis-skill/tree/c2f64a1/skills/bachelor-thesis-review), phiên bản 0.4.0 tại commit `c2f64a1`. Bản Tech Retail được rà là thư mục làm việc tại commit nền `37d7755`, bao gồm các thay đổi trên máy chưa commit. Đây là lần rà đầu tiên được ghi trong file này.

Phạm vi gồm tài liệu kỹ thuật, mã và kiểm thử liên quan đến đặt hàng, VNPay, chatbot, danh mục sơ đồ và một lượt đo JMeter. Đã dùng trình kiểm tra của tác giả trên bản sao tám tài liệu Markdown kỹ thuật, rồi đối chiếu thủ công các cảnh báo với nguồn. Các bộ đếm tự động trên tài liệu vận hành không đại diện cho số lỗi của quyển đồ án.

### Cảnh báo cần xử lý

| # | Tiêu chí | Mức | Bằng chứng và đề xuất | Nguồn | Quyết định của sinh viên |
|---|---|---|---|---|---|
| 1 | Trung thực | Cao | [Kết quả lịch sử ngày 22/10](TEST_RESULTS.md) ghi 133 Vitest và 4 Node thành công. Lượt chạy ngày 30/11 có 143/145 Vitest và 7/7 Node thành công. Cả hai lỗi nằm ở cùng kỳ vọng tại [CustomerLayout.test.jsx, dòng 47](../shared/CustomerLayout.test.jsx#L47). [ProductChat.jsx, dòng 56](../fe/src/components/ProductChat.jsx#L56) truyền thêm tín hiệu hết hạn 10 giây. Giữ mốc thời gian cạnh mỗi kết quả. Cập nhật kỳ vọng của hai ca để kiểm tra cả tín hiệu và giữ phép kiểm hành vi khi bật/tắt chatbot, rồi chạy lại. | [Agent] | |
| 2 | Logic | Cao | [Bảng truy vết, dòng 27](REQUIREMENTS_TRACEABILITY.md#L27) ghi cổng thanh toán ngoài phạm vi. [Danh sách tích hợp, dòng 3](DEFERRED_INTEGRATIONS.md#L3) còn ghi chưa xác nhận giao dịch hoàn tất. [Nhật ký VNPay, dòng 91](VNPAY_SANDBOX.md#L91) ghi QueryDR đã xác minh một giao dịch NCB sandbox thành công và thiếu bằng chứng IPN tự động cho lượt này. [Cấu hình URL, dòng 123–127](../be/config/urls.py#L123) có các đường dẫn bắt đầu, tra cứu và nhận thông báo. Ghi riêng tích hợp sandbox, giao dịch đã đối soát, việc nhận IPN tự động và giới hạn tiền thật. Lần rà này kiểm tra tài liệu, mã và đường dẫn API. | [Agent] | |
| 3 | Logic | Trung bình | [Bảng truy vết, dòng 27](REQUIREMENTS_TRACEABILITY.md#L27) liệt kê guest checkout trong các luồng đã kiểm tra. [Quy tắc nghiệp vụ, dòng 35](BUSINESS_RULES.md#L35) yêu cầu đăng nhập khi đặt hàng. [Ca kiểm thử, dòng 26](../be/tests/test_customer_orders.py#L26) kiểm tra chặn tài khoản ẩn danh, còn ca ở dòng 85 kiểm tra gắn đơn với người đăng nhập. Đánh dấu lượt demo khách vãng lai là lịch sử và dùng luồng đăng nhập trong kịch bản bảo vệ. | [Agent] | |
| 4 | Bố cục và truy vết | Trung bình | [Bảng F01–F19, dòng 3](REQUIREMENTS_TRACEABILITY.md#L3) ghi rõ mã tạm. Thư mục [Sequence Diagram](../../Sequence%20Diagram/) có 21 ảnh tên UC01–UC21. Bảng hiện chưa nối từng mã F với tên sơ đồ cụ thể. Bổ sung cột UC hoặc đường dẫn hình sau khi mở sơ đồ xác nhận nghiệp vụ. Không suy ra F09 tương ứng UC09 chỉ vì cùng số. | [Agent] | |
| 5 | Văn phong | Thấp | [README ứng dụng, dòng 89](../README.md#L89) có các cụm “đủ278 identities”, “còn11” và “có7”. Khi dùng số liệu trong chương dữ liệu, có thể viết “Bộ dữ liệu nguồn có 278 bản ghi. Sau rà soát, danh mục còn 264 sản phẩm đang bán.” Dẫn thêm [tài liệu rà soát danh mục](CATALOG_DATA_REVIEW.md). | [Agent] | |

Có 2 cảnh báo mức cao, 2 trung bình và 1 thấp. Tiêu chí trình bày chưa đánh giá được trên bản in. Cột cuối dành cho sinh viên.

### Bằng chứng đã kiểm tra

- **Tải và độ trễ.** Đọc [log JMeter gốc](../.runtime/jmeter/auth100-20261121/authenticated100.jtl). Từ mốc kết thúc hàng rào đồng bộ đầu tiên, khớp với `hold_start_ms` trong [summary.json](../.runtime/jmeter/auth100-20261121/summary.json), lọc các yêu cầu có nhãn SOAK bắt đầu trong 600 giây tiếp theo. Có 11.571 yêu cầu duyệt danh mục hoặc xác nhận phiên, 0 lỗi, trung bình 160,22 ms và p95 518 ms theo nội suy vị trí 0,95 × (n + 1). Riêng bước đăng nhập có 100 mẫu, 0 lỗi và p95 4.353,7 ms. Các số này khớp [báo cáo ngày 21/11](JMETER_AUTH100_RESULTS_2026-11-21.md). Đây là phép tính lại trên lần chạy cũ ở máy cục bộ. Git bỏ qua log gốc trong `.runtime`. Khi trình bày số liệu, trích đúng cửa sổ đo và chuẩn bị bản tổng hợp để người đọc đối chiếu.
- **Giao diện.** Chạy `npm.cmd run test:ui` từ thư mục ứng dụng. Node thành công 7/7, Vitest thành công 143/145 ở 22 file. Hai ca lỗi sử dụng cùng một phép so khớp tham số gọi API. Lỗi này làm gián đoạn phép kiểm hành vi ở phía sau. Hành vi hiển thị chatbot trên trình duyệt vẫn cần xác nhận riêng.
- **Backend.** Chạy `manage.py check` bằng môi trường Python của đồ án. Django báo 0 vấn đề. Số ca Django trong các tài liệu là kết quả lịch sử. Lần rà này chưa chạy lại toàn bộ bộ kiểm thử MySQL.

### Giới hạn của lần rà

Trong thư mục dự án đã kiểm tra, chưa tìm thấy quyển báo cáo Word/PDF, nguồn LaTeX/Typst hoặc bản thảo Markdown toàn văn được xác định là bản nộp. Chưa có mẫu khoa được xác nhận cho lần rà này. Vì vậy chưa đối chiếu được bố cục liên chương, tóm tắt với kết luận, danh mục trích dẫn, lề, font, số trang, chú thích và độ dễ đọc của sơ đồ khi in. Chưa thấy file xác nhận phiên bản của sinh viên trong thư mục tài liệu. Biên bản ghi nhận bằng chứng để sinh viên và giảng viên xem xét.
