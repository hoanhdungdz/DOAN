# Test 100 người dùng đăng nhập và duy trì tải 10 phút — 21/11/2026

## Kết quả quan sát

Đăng nhập đồng thời **100 tài khoản**, thành công
**100**, lỗi **0**. Các yêu cầu đăng nhập
được Synchronizing Timer giải phóng cùng lúc; độ lệch giữa thời điểm bắt đầu
yêu cầu đầu và cuối là **4 ms**.

Cửa sổ duy trì tải 600 giây: **22:07:00 21/11/2026** đến
**22:17:00 21/11/2026**, giờ Việt Nam. Trong cửa sổ này có
**11571 yêu cầu duyệt danh mục/xác nhận phiên**, **0 lỗi**,
tỷ lệ lỗi **0.0%**, trung bình **160.22 ms**,
p95 **518.0 ms**, chậm nhất **3781 ms**.
Lưu lượng trung bình trong 600 giây: **19.29 yêu cầu/giây**.

Thời gian đăng nhập trung bình **3913.58 ms**, p95
**4353.7 ms**, chậm nhất **4384 ms**.
Các yêu cầu sau barrier tiếp tục trong **625.806 giây**
vì mỗi người dùng hoàn thành vòng thao tác đang dở trước khi đăng xuất.

Kết quả này chỉ chứng minh khả năng hoạt động trong khoảng thời gian và tải
đã đo; không xác định thời gian tối đa trước khi hỏng hay số người dùng tối đa.

## Kịch bản và kỹ thuật

Đây là kiểm thử tải và kiểm thử độ bền có thời hạn (load/soak), dùng Apache
JMeter 5.6.3 CLI. 100 thread tương ứng 100 tài khoản khách hàng khác nhau,
100 cookie jar riêng. Luồng: lấy CSRF → đồng bộ 100 yêu cầu đăng nhập email/
mật khẩu → kiểm tra đúng danh tính → chờ đủ nhóm → duy trì tải 10 phút →
đăng xuất → kiểm tra phiên đã hết đăng nhập.

Mỗi người dùng lặp lại: kiểm tra phiên `/auth/me/`, xem danh sách sản phẩm,
tìm laptop, lọc laptop giá không quá 15 triệu, xem chi tiết một sản phẩm.
Trước mỗi yêu cầu có thời gian nghĩ ngẫu nhiên 4,5–5,5 giây. Vì vậy đây là
100 người dùng có phiên hoạt động với thao tác cách quãng; không phải 100
yêu cầu luôn được xử lý trong cùng một thời điểm.

JSR223 Assertions kiểm tra mã HTTP, JSON, email phải đúng với từng thread,
dữ liệu danh mục không rỗng, sản phẩm hoạt động, kết quả tìm laptop, biến thể
đạt giới hạn giá, slug chi tiết và trạng thái đã đăng xuất. Không chỉ đếm
HTTP 200. Mã 429, timeout hoặc lỗi danh tính vẫn được giữ là lỗi trong JTL.

Đồng bộ đăng nhập diễn ra sau ramp-up 10 giây để chuẩn bị CSRF. Thời gian
chuẩn bị, đăng nhập, control barrier, duy trì tải và đăng xuất được phân tích
riêng; control samples không được tính là yêu cầu duyệt sản phẩm.

## Từng phút duy trì tải

| Phút | Yêu cầu | Lỗi | Trung bình ms | p95 ms | Chậm nhất ms |
|---|---:|---:|---:|---:|---:|
| 1 | 1022 | 0 | 586.40 | 3,120.50 | 3781 |
| 2 | 1179 | 0 | 127.22 | 470.00 | 780 |
| 3 | 1156 | 0 | 152.96 | 544.00 | 880 |
| 4 | 1170 | 0 | 146.00 | 597.35 | 955 |
| 5 | 1176 | 0 | 98.78 | 331.00 | 701 |
| 6 | 1177 | 0 | 94.22 | 294.10 | 545 |
| 7 | 1174 | 0 | 94.58 | 301.00 | 693 |
| 8 | 1180 | 0 | 99.86 | 319.90 | 688 |
| 9 | 1165 | 0 | 151.07 | 529.40 | 893 |
| 10 | 1172 | 0 | 106.73 | 379.00 | 798 |

Phút đầu có đợt chậm khi cả nhóm cùng bắt đầu thao tác. Không dùng p95 tổng
để che đi đợt chậm này; cần xem cả bảng theo phút. Percentile ở đây dùng
nội suy theo vị trí p×(n+1), phù hợp cách tính dashboard JMeter ở lượt này.

## Theo API — toàn bộ lượt chạy, gồm phần kết thúc vòng thao tác

| Nhãn JMeter | Yêu cầu | Lỗi | Trung bình ms | p95 ms | Chậm nhất ms |
|---|---:|---:|---:|---:|---:|
| AUTH 01 CSRF | 100 | 0 | 4.32 | 6.00 | 36 |
| AUTH 02 Login | 100 | 0 | 3,913.58 | 4,353.70 | 4384 |
| AUTH 03 Logout | 100 | 0 | 36.86 | 95.95 | 160 |
| AUTH 04 Logged out | 100 | 0 | 33.51 | 91.75 | 384 |
| CONTROL All users authenticated | 100 | 0 | 182.69 | 185.00 | 186 |
| SOAK 01 Session identity | 2394 | 0 | 30.53 | 83.00 | 385 |
| SOAK 02 Product list | 2394 | 0 | 272.40 | 649.50 | 3781 |
| SOAK 03 Search laptop | 2394 | 0 | 272.74 | 686.00 | 3681 |
| SOAK 04 Filter price | 2394 | 0 | 178.37 | 583.25 | 2626 |
| SOAK 05 Product detail | 2394 | 0 | 48.08 | 148.25 | 965 |

## Ngưỡng đề xuất và đánh giá

Các mục tiêu ban đầu cho bài test này: 100/100 đăng nhập thành công, p95
đăng nhập ≤5 giây, p95 duyệt danh mục trong cửa sổ 10 phút ≤1 giây, lỗi
duyệt danh mục <1%. Đây là ngưỡng kiểm thử đề xuất, không phải SLA đã cam kết.

- `login_100_of_100`: ĐẠT.
- `login_p95_at_most_5s`: ĐẠT.
- `soak_p95_at_most_1s`: ĐẠT.
- `soak_errors_below_1_percent`: ĐẠT.

Các ngưỡng percentile tổng không đồng nghĩa mọi yêu cầu đều dưới ngưỡng.
Đặc biệt cần cải thiện đợt truy cập đồng bộ ban đầu nếu yêu cầu sản phẩm là
p95 ≤1 giây ở từng phút, thay vì chỉ trên toàn bộ cửa sổ.

## Phiên, tài nguyên và phục hồi

Bộ theo dõi định kỳ 5 giây ghi nhận số phiên đang đăng nhập theo user ID
trong MySQL, không suy ra từ số thread. Phân bố số phiên trong cửa sổ:
**{"100": 115}** (số phiên: số lần đo).
Đo từ 2026-11-21T22:07:25.814461+07:00 đến 2026-11-21T22:16:56.730691+07:00; bộ theo dõi được khởi động
lại sau khi sửa cách chọn PID MySQL nên không có số liệu tài nguyên cho
giai đoạn đăng nhập/đầu cửa sổ trước mốc lấy mẫu này.

- CPU toàn máy trung bình ở các mẫu: 19.46%; cao nhất ở mẫu 5 giây: 40.97%.
- RAM khả dụng thấp nhất ở mẫu: 3425.91 MB.
- RAM tiến trình phục vụ Django trong các mẫu: 173.74–185.56 MB.
- MySQL `Threads_connected` cao nhất lấy mẫu: 22; cấu hình `max_connections=151`.
- Không đọc được bộ nhớ tiến trình dịch vụ MySQL bằng quyền hiện tại; các giá trị 0 trong cột RAM/CPU MySQL của CSV không phải số đo sử dụng thực.
- Kiểm tra phục hồi sau tải: {"catalog_status": 200, "catalog_ms": 28.6, "catalog_count": 264, "login_status": 200, "login_ms": 271.92, "identity_verified": true, "logout_status": 200}.

Các con số cao nhất lấy mẫu không chứng minh không có đỉnh ngắn hơn 5 giây.
CPU toàn máy bao gồm JMeter và các ứng dụng khác đang chạy.

## Môi trường và giới hạn

- Windows, 12 bộ xử lý logic; Python 3.14.6, Django 5.2.18, DEBUG=True.
- Django development server tại `127.0.0.1:8001`, MySQL trên cùng máy; JMeter cũng chạy trên máy này.
- Giữ nguyên hasher mật khẩu, CSRF và throttle hiện tại; không tăng hạn mức hoặc giảm độ khó băm mật khẩu.
- Mỗi thread dùng một `X-Forwarded-For` riêng thuộc dải mô phỏng 198.18.0.x, chỉ gửi đến backend local. DRF hiện dùng header này với `NUM_PROXIES=None`, nên 100 lần đăng nhập không bị gộp vào hạn mức 10 lần/phút của một IP. Đây là mô phỏng danh tính IP, không phải 100 IP mạng thật.
- Kết quả không đại diện cho môi trường Internet, TLS, proxy, tải ảnh/render trình duyệt, OAuth Google/Facebook, tạo đơn, thanh toán hay chatbot/Gemini.
- Chưa chạy đến điểm sập và chưa kiểm tra lâu hơn cửa sổ này. Không suy ra khả năng phục vụ vô hạn từ kết quả 10 phút.

## Dọn dữ liệu và bằng chứng

Tài khoản MySQL không có quyền tạo database test riêng. Đã dùng 100 tài khoản
test tạm và 1 tài khoản preflight không có quyền quản trị trên database hiện
tại, có manifest ID/email riêng. Sau test đã xóa **101 tài khoản**,
**101 hồ sơ khách test** và dọn phiên còn thuộc các ID test;
còn **0 tài khoản test**. File mật khẩu CSV và probe đã bị xóa.

So sánh số bản ghi và SHA-256 của 17 model trước tạo fixture và sau cleanup:
**không thay đổi**.
Không tạo đơn hàng hoặc thanh toán trong bài test. Việc tạo/xóa fixture có
thể làm tăng bộ đếm AUTO_INCREMENT; không đặt lại các bộ đếm trên database.

Kịch bản: `tests/jmeter/authenticated-soak.jmx`.
Hướng dẫn: `tests/jmeter/AUTHENTICATED_LOAD.md`.
Bằng chứng local (Git bỏ qua) tại `.runtime/jmeter/auth100-20261121/`:

- `authenticated100.jtl`, `authenticated100.log`: kết quả từng yêu cầu và log.
- `report/index.html`: dashboard JMeter, gồm cả các phase.
- `summary.json`: thống kê riêng login, từng API, từng phút và cửa sổ 10 phút.
- `resources.csv`, `environment.json`: tài nguyên, phiên và môi trường.
- `cleanup-result.json`, `recovery.json`: dọn fixture và kiểm tra phục hồi.

Các lượt smoke/hiệu chỉnh 2 người dùng nằm ở file riêng; không cộng vào kết
quả chính thức 100 người dùng. Muốn nộp bằng chứng cùng báo cáo, sao chép cả
dashboard và JTL; thư mục `.runtime/` không tự được đưa lên Git.
