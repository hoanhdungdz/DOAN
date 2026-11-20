# Độ ổn định của chatbot Gemini

Model chính là `gemini-3.5-flash-lite`. Khi có model dự phòng, lần gọi đầu gặp
timeout, mất kết nối hoặc HTTP 500/502/503/504 sẽ chuyển ngay sang
`gemini-3.1-flash-lite`. Sau lỗi của model chính, backend chỉ gọi model dự phòng
trong 60 giây. Mỗi lượt chat dùng ngân sách chờ Gemini được cấu hình bởi
`GEMINI_REQUEST_BUDGET_SECONDS` (mặc định 30 giây). Embedding và tạo câu trả lời
dùng chung thời hạn này. Khi có hai model, model chính dùng tối đa một nửa thời
gian còn lại, tối đa `GEMINI_MODEL_TIMEOUT_SECONDS`. Model dự phòng dùng thời
gian còn lại, kể cả khi đang trong khoảng bỏ qua model chính.
Nếu hết thời gian trong lúc chờ DNS, header hoặc nội dung, backend
trả kết quả tra cứu danh mục. Mỗi tiến trình Django cho phép tối đa bốn lượt gọi
Gemini tương tác đồng thời. Khi cả bốn đang bận, lượt mới chuyển sang tra cứu
trong cửa hàng ngay. Truy vấn database và truyền phản hồi về trình duyệt có thể
làm tăng tổng thời gian. Các câu tra giá đơn giản như “Có laptop nào dưới
15 triệu không?” đi thẳng vào danh mục và lấy giá hiện tại.

Chat đọc chỉ mục có sẵn. Chạy `manage.py rebuild_rag_index` để cập nhật vector
ngoài luồng trả lời. Chat khớp từ khóa với dữ liệu hiện tại khi thiếu vector
hợp lệ hoặc khi lượt tạo vector cho câu hỏi thất bại. Lượt embedding trên web
có một lần gọi với ngân sách 3 giây. Nếu API web không phản hồi, sau 65 giây
khung chat kết thúc trạng thái chờ và cho gửi lại.

Không chuyển model khi bị từ chối xác thực, yêu cầu sai, chứng chỉ TLS lỗi hoặc
HTTP 429. Nếu cả hai model không đáp ứng hoặc hết thời gian, web vẫn thông báo
đang dùng kết quả lọc danh mục thay cho câu trả lời AI.

Các biến tùy chọn trong `be/.env` (không điền API key vào frontend):

```dotenv
GEMINI_FALLBACK_MODEL=gemini-3.1-flash-lite
GEMINI_REQUEST_BUDGET_SECONDS=30
GEMINI_MODEL_TIMEOUT_SECONDS=12
RAG_ANSWER_CACHE_SECONDS=300
```

Đặt `GEMINI_FALLBACK_MODEL=` để tắt model dự phòng. Model dự phòng phải được API
key hiện tại cấp quyền sử dụng và hỗ trợ `generateContent` cùng structured output.
Đặt `RAG_ANSWER_CACHE_SECONDS=0` để tắt cache câu trả lời.

Cache mặc định lưu 5 phút, chỉ chứa câu trả lời đã kiểm tra và các nguồn/ID công
khai. Khóa cache là hash của câu hỏi đã loại thông tin nhạy cảm, ngữ cảnh hội
thoại đã lọc, bộ lọc, model, hash tài liệu và tập biến thể đủ điều kiện. Đổi
nguồn, thông số, câu hỏi, chi nhánh hoặc tập sản phẩm hợp lệ sẽ tạo khóa khác.
Giá, số tồn, thẻ sản phẩm và thời điểm kiểm tra không được lưu trong cache; chúng
được truy vấn lại từ database cho mỗi kết quả. Không cache câu trả lời lỗi hoặc
danh mục dự phòng. Cache mặc định của Django chỉ dùng trong từng tiến trình;
khởi động lại backend sẽ xóa cache này.

Ngữ cảnh gửi model giới hạn 6 nguồn và 8 biến thể, đầu ra tối đa 1000 token;
prompt yêu cầu trả lời ngắn, tối đa 150 từ. Điều này không bảo đảm độ trễ của
dịch vụ bên ngoài nhưng giảm lượng dữ liệu cần xử lý.

Khi chạy development/debug, log tại `.runtime/ai.log` ghi model, phương thức,
mã HTTP, loại lỗi, giai đoạn kết nối/chờ header/đọc nội dung và thời gian chờ.
API key, prompt và nội dung lỗi từ nhà cung cấp được giữ ngoài log.

```powershell
Get-Content .runtime/ai.log -Tail 20 -Wait
```

Sau khi thay `.env`, khởi động lại Django. Sau khi cập nhật code, gửi một câu hỏi
mới: những thông báo dự phòng cũ trong giao diện không tự thay đổi. Retry và
model dự phòng vẫn có thể phát sinh lượt gọi/token; không có bảo đảm hết lỗi 503.

## Xác minh ngày 19/11/2026

- 56 kiểm thử transport và RAG qua database SQLite trong bộ nhớ đã đạt. Các
  kiểm thử dùng phản hồi Gemini mô phỏng, không gọi API trả phí hoặc ghi MySQL.
- Đã kiểm tra cache bỏ qua provider khi trúng cache, giá/tồn kho vẫn mới, hết hạn
  sau 5 phút, thay thông số/ngân sách/chi nhánh/ngữ cảnh làm mất hiệu lực cache,
  không cache lỗi hoặc phản hồi không hợp lệ.
- Kiểm tra mã tĩnh bằng Ruff và `git diff --check` đã đạt.
- API danh sách model xác nhận key có quyền thấy cả model chính và dự phòng,
  đều hỗ trợ `generateContent`.
- Qua proxy web `127.0.0.1:5173`, câu hỏi tiếp theo “Tôi làm văn phòng, ưu tiên
  máy nhẹ và pin lâu. Hãy chọn 3 mẫu phù hợp nhất và giải thích lý do.” sau câu
  laptop dưới 15 triệu trả `mode: rag` trong 11,12 giây, kèm ba sản phẩm đúng
  ngân sách và giải thích lựa chọn. Kiểm thử mô phỏng xác nhận khi model lỗi,
  danh mục dự phòng vẫn giữ loại máy, ngân sách và chi nhánh từ hội thoại.
