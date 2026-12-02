# Đối chiếu và chạy JMeter theo video — 21/11/2026

Đã đọc đủ 3 trang bản chép lời “BTL Jmeter PTIT nhóm 2 cô Đỗ Thị Bích Ngọc”
người dùng cung cấp. Nội dung có một lượt minh họa 100 truy cập trang chủ và
3 kịch bản chính: 1.000 truy cập trang chủ, 1.000 đăng nhập, 1.000 đặt hàng.
Đã tạo và chạy đủ các lượt tương ứng trên TechRetail, không dùng lại số liệu
lỗi của hệ thống Electro trong video.

## Kết quả thực đo

Các lượt chính chạy khoảng 22:40:57–22:42:03, giờ Việt Nam. Mỗi thread gửi
một yêu cầu, ramp-up 0 giây và có Synchronizing Timer trước yêu cầu chính.
Không retry tự động để che lỗi.

| Kịch bản | Yêu cầu | Thành công | Lỗi | Tỷ lệ lỗi | p95 của yêu cầu thành công |
|---|---:|---:|---:|---:|---:|
| Trang chủ, 100 người mô phỏng | 100 | 100 | 0 | 0% | 187,95 ms |
| Trang chủ, 1.000 người mô phỏng | 1.000 | 672 | 328 | 32,80% | 1.028 ms |
| Đăng nhập, 1.000 tài khoản | 1.000 | 151 | 849 | 84,90% | 6.804 ms |
| Đặt hàng, 1.000 tài khoản | 1.000 | 83 | 917 | 91,70% | 3.581 ms |

**Cấu hình local hiện tại không đáp ứng được đợt 1.000 yêu cầu đồng thời**
ở cả ba kịch bản. Theo mục tiêu đề xuất lỗi <1%, ba lượt 1.000 đều chưa đạt.
Đây là nhận định về tải dồn trên môi trường đã đo, không phải kết luận rằng
website không thể có 1.000 người đang mở trang hoặc hệ thống triển khai sẽ có
cùng giới hạn. Bài 100 phiên có thời gian nghĩ, duy trì 10 phút đã chạy trước
đó là một workload khác.

## Summary Report

Thời gian tính bằng ms; Std. Dev. là độ lệch chuẩn tổng thể của các mẫu.

| Kịch bản | Average | Min | Max | Std. Dev. | Throughput request/s |
|---|---:|---:|---:|---:|---:|
| Homepage 100 | 145,49 | 110 | 189 | 25,80 | 526,32 |
| Homepage 1.000 | 594,42 | 59 | 1.037 | 269,41 | 959,69 |
| Login 1.000 | 1.204,46 | 15 | 6.809 | 2.266,60 | 146,74 |
| Order 1.000 | 370,88 | 52 | 3.683 | 668,84 | 271,44 |

Các số throughput là thống kê từ JTL/dashboard, tính trên khoảng mẫu đầu
đến mẫu cuối. Tóm tắt CLI còn tính thời gian xử lý bộ test/listener nên có
thể khác. Throughput và Average trong bảng gồm cả yêu cầu lỗi; nhiều kết nối
bị từ chối nhanh làm giảm Average, không có nghĩa xử lý nghiệp vụ nhanh hơn.
Vì vậy bảng kết quả chính còn đưa p95 của riêng các yêu cầu thành công.

| Kịch bản | Received KB/s | Sent KB/s | Avg. Bytes |
|---|---:|---:|---:|
| Homepage 100 | 419,41 | 61,16 | 816 |
| Homepage 1.000 | 1.373,10 | 74,95 | 1.465,11 |
| Login 1.000 | 356,07 | 10,79 | 2.484,85 |
| Order 1.000 | 716,51 | 14,57 | 2.702,98 |

Các chỉ số byte dùng cách ghi nhận của JMeter, có cả mẫu lỗi và thông tin lỗi
do client tạo ra; không diễn giải thành băng thông thuần dữ liệu nghiệp vụ.

## Phân loại lỗi và phục hồi

- Homepage 1.000: 672 HTTP 200; 328 `HttpHostConnectException`, kết nối bị từ chối.
- Login 1.000: 151 HTTP 200; 835 kết nối bị từ chối; 14 HTTP 503 với `DATABASE_BUSY`.
- Order 1.000: 83 HTTP 201; 917 kết nối bị từ chối.
- Không có phản hồi 429 trong ba lượt chính này; không có timeout được ghi trong JTL.

Lỗi kết nối bị từ chối không có mã HTTP, không phải HTTP 400 như cách diễn
giải chưa chính xác trong bản chép lời. Các lỗi này chỉ ra khả năng tiếp nhận
kết nối của đường chạy local đã bị vượt ở workload này. `DATABASE_BUSY` là
lỗi lớp cơ sở dữ liệu; chỉ từ mã này chưa xác định được nguyên nhân SQL cụ thể.
Không quy toàn bộ lỗi cho hạn mức MySQL hoặc cho code nghiệp vụ khi chưa có
bằng chứng chi tiết hơn.

Sau tải, trang chủ trả HTTP 200 trong khoảng 4,94 ms và API danh mục trả 200
trong khoảng 32,84 ms ở hai yêu cầu kiểm tra. Điều này xác nhận các dịch vụ
đã phục hồi ở thời điểm kiểm tra, không chứng minh ổn định dài hạn.

## Kiểm tra đầu vào, phiên và đơn hàng

- Homepage: GET `/` tại Vite `127.0.0.1:5173`, yêu cầu HTML có phần tử root của SPA.
- Login: POST `/api/v1/auth/login/` tại `127.0.0.1:8002`, JSON email/password, cookie và header CSRF hợp lệ; kiểm tra email trả về đúng từng tài khoản.
- Order: POST `/api/v1/orders/`, session cookie riêng, CSRF, Idempotency-Key riêng, 2 sản phẩm mỗi đơn; COD/PICKUP; kiểm tra HTTP 201, chủ đơn, trạng thái, số lượng và tổng tiền.

TechRetail sử dụng session và CSRF, không dùng bearer token cho luồng này.
Online checkout không dùng CASH, nên thay ví dụ của video bằng COD đúng API.
Phiên và giỏ 2 sản phẩm được chuẩn bị trước lượt đặt hàng; thời gian tạo phiên
và giỏ không được cộng vào độ trễ đặt đơn. Lượt login riêng vẫn kiểm tra mật
khẩu thực bằng hasher hiện tại.

Các request start trong mỗi lượt trải trên khoảng 8 ms (homepage 100), 48 ms
(homepage 1.000), 78 ms (login) và 52 ms (order). Ramp-up 0 không bảo đảm tuyệt
đối mọi request ở một thời điểm; đã đo độ lệch thay vì giả định.

Đối chiếu MySQL test sau lượt đặt hàng:

- Đúng 83 order ID từ các phản hồi thành công tồn tại trong DB, khớp chủ đơn.
- 83 khách khác nhau; mỗi đơn đủ 2 dòng, tổng tiền đúng, trạng thái PENDING/UNPAID.
- Mỗi sản phẩm mở đầu có 1.100 đơn vị trong **bản sao tồn kho**; on_hand vẫn 1.100.
- Reserved = 89 cho mỗi sản phẩm, khớp tổng reservation ACTIVE; gồm 83 đơn chính và 6 đơn probe/smoke. Không âm kho, không giữ hàng vượt on_hand.
- Các đơn probe/smoke được tách bằng Idempotency-Key, không cộng vào 83 đơn chính.

## Đối chiếu các bước trong video

| Nội dung trong bản chép lời | Đã thực hiện cho TechRetail |
|---|---|
| Thread Group, số user, loop, ramp-up | Một plan riêng mỗi kịch bản, 1.000 thread, loop 1, ramp 0 |
| HTTP Request GET trang chủ | Đã chạy 100 và 1.000 mẫu |
| HTTP POST login và Content-Type JSON | Đã chạy, có thêm CSRF đúng yêu cầu của ứng dụng |
| POST order có xác thực và giỏ hàng | Đã chạy với 1.000 session riêng và giỏ 2 sản phẩm |
| Tắt nhóm không cần chạy | Ba JMX riêng, chạy tuần tự để không trộn workload |
| Summary Report | Có listener và `summary-report.csv`, dashboard statistics |
| View Results Tree | Có listener để nạp JTL offline, xem status/timing/assertion; mẫu response riêng |
| Graph Results | Có listener và biểu đồ trong HTML dashboard |
| Average, Min, Max, Std. Dev., Error %, Throughput, KB/s, Avg. Bytes | Đã xuất đủ ra CSV và báo cáo |
| Đếm thành công/thất bại | Đã đếm bằng JTL và đối chiếu DB đối với đặt hàng |

Listener GUI được để disabled trong lúc tạo tải và có thể bật để nạp JTL
sau test. Đây là thay đổi cách thực thi để giữ GUI khỏi ảnh hưởng tải, vẫn
có các bằng chứng tương ứng. CSV JTL không lưu đầy đủ response body; HTML
trang chủ và JSON đơn mẫu được lưu riêng. Không khẳng định JTL CSV chứa
toàn bộ body khi mở View Results Tree.

Độ lệch chuẩn không phải Max−Min; Max−Min là khoảng biến thiên. Ramp-up là
thời gian khởi động cả nhóm thread, không phải timeout phản hồi của server.
GET trang chủ không đồng nghĩa đăng nhập, và chỉ lấy HTML shell của SPA,
chưa chạy/render JavaScript hay tải đủ tài nguyên như trình duyệt.

## Môi trường, dữ liệu và phạm vi kết luận

JMeter 5.6.3, Java 11, Windows; frontend Vite và backend Django development
server cùng MySQL trên máy người dùng. Giữ nguyên hasher, CSRF, throttle và
giới hạn kết nối. Mỗi tài khoản dùng một X-Forwarded-For mô phỏng riêng trong
dải 198.18.x.x do DRF hiện dùng header này; không phải 1.000 IP mạng thật.

MySQL không cho tạo database riêng, nên đã tạo 53 bảng có prefix ngẫu nhiên
cho toàn bộ model của tiến trình test. Wrapper SQL chặn truy cập các bảng gốc
từ server test; chỉ sao chép catalog/store/inventory, không sao chép dữ liệu
người dùng hay thanh toán thật. Tất cả đơn và giữ hàng nằm trong các bảng test.

Sau khi dừng server test, đã xóa đúng 53 bảng trong manifest; không còn bảng
thuộc prefix của lượt này. Số bản ghi và SHA-256 dữ liệu của cả 49 model gốc
khớp mốc trước tạo fixture. File CSV chứa mật khẩu/session đã được xóa.

Theo monitor 1 giây, CPU toàn máy có mẫu đạt 100%; RAM khả dụng thấp nhất
khoảng 4.664 MB. Đây là CPU chung, gồm cả JMeter và ứng dụng khác; không thể
từ đó kết luận riêng backend dùng 100% CPU. Máy tạo tải và máy nhận tải là
một nên kết quả chịu ảnh hưởng cạnh tranh tài nguyên. Chưa thử máy chủ triển
khai, phân phối tải nhiều máy, OAuth, thanh toán VNPay hoặc chatbot.

Đây là các stress scenario có giới hạn, chưa tìm chính xác điểm bão hòa bằng
tăng từng mức user. Kết quả 1.000 request lỗi cao cũng không bác bỏ kết quả
100 người dùng thao tác cách nhau khoảng 5 giây trong bài soak trước.

## File và bằng chứng

Hướng dẫn chạy và dọn fixture: `tests/jmeter/VIDEO_DEMO.md`.
Plans: `video-homepage.jmx`, `video-login.jmx`, `video-order.jmx` trong cùng thư mục.

Bằng chứng local tại `.runtime/jmeter/video-demo-20261121-v3/`:

- Bốn JTL/log tương ứng homepage-100, homepage-1000, login-1000, order-1000.
- Bốn thư mục `*-report/index.html` do JMeter tạo.
- `summary-report.csv`, `summary.json`: đầy đủ thống kê, đã đối chiếu dashboard.
- `database-results.json`: đối chiếu order ID, chủ đơn, dòng hàng và reservation.
- `resources.csv`, `recovery.json`: tài nguyên và kiểm tra sau tải.
- `homepage-example.html`, `order-example.json`: response mẫu trước tải.
- `cleanup-results.json`: kết quả dọn bảng và so sánh dữ liệu gốc.

Các lượt chuẩn bị/smoke là file riêng, không cộng vào kết quả chính. Dữ liệu
`.runtime/` được Git bỏ qua; muốn nộp bằng chứng cần kèm JTL và nguyên thư mục
dashboard. Không đưa CSV mật khẩu/session vào Git hoặc hồ sơ nộp.
