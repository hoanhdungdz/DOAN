# Kết quả JMeter — 21/11/2026

## Phạm vi và môi trường

Đã chạy Apache JMeter 5.6.3 ở chế độ CLI, Java 11.0.16.1, trên Windows.
Đích test là Django development server tại `http://127.0.0.1:8001`, kết nối
MySQL của dự án, có 264 sản phẩm trong danh mục tại thời điểm kiểm tra.
Không thay đổi cấu hình giới hạn API: khách chưa đăng nhập có hạn mức
120 yêu cầu/phút/IP. Toàn bộ người dùng mô phỏng dùng chung IP loopback.

Test plan: `tests/jmeter/catalog.jmx`. Các yêu cầu đều là GET; không tạo đơn,
không thanh toán và không gọi dịch vụ Gemini hoặc VNPay.

## Ca kiểm thử và kiểm tra đầu ra

| ID | Yêu cầu / dữ liệu vào | Kết quả mong đợi |
|---|---|---|
| JM-01 | `GET /api/v1/products/?page_size=12` | HTTP 200; JSON có count, results; từ 1 đến 12 sản phẩm hoạt động, có id, tên, slug và biến thể |
| JM-02 | Thêm `search=laptop` | Như JM-01; tên sản phẩm hoặc hãng khớp từ laptop |
| JM-03 | `search=laptop&price_max=15000000&sort=price&page_size=12` | Như JM-02; mỗi sản phẩm có ít nhất một biến thể hoạt động giá không quá 15 triệu |
| JM-04 | Chi tiết slug `apple-mac-mini-m5-pro-15cpu-16gpu-24gb-1tb-2026-chinh-hang-apple-viet-nam` | HTTP 200; đúng slug, có tên, danh sách biến thể và thông số |
| JM-05 | Tải dồn từ một IP | Có phản hồi 429 khi cạn hạn mức; không có HTTP 5xx hoặc timeout |
| JM-06 | Gọi lại sau thời gian chờ | API trả HTTP 200 trở lại |

JSR223 Assertions kiểm tra nội dung JSON ở JM-01 đến JM-04, ngoài mã HTTP.
JM-03 gửi tham số sắp xếp nhưng chưa tự động đối chiếu thứ tự giá toàn trang.
Timeout kết nối được đặt 3 giây, timeout phản hồi 10 giây.

## Lượt tải bình thường

20 người dùng mô phỏng, tăng tải trong 30 giây, thời lượng cấu hình 180 giây,
nhịp tổng 90 yêu cầu/phút. Chạy khoảng 21:47:47–21:50:48, giờ Việt Nam.
Thời gian từ mẫu đầu đến khi mẫu cuối hoàn tất là 178,676 giây; tổng số mẫu
có thể không chia đều cho từng API do hết thời lượng giữa vòng lặp.

Ngưỡng đánh giá đề xuất cho lượt này: p95 không quá 1.000 ms và tỷ lệ lỗi
nhỏ hơn 1%. Đây là mục tiêu kiểm thử của lượt chạy, chưa phải SLA triển khai.

| API | Số yêu cầu | Trung bình (ms) | p95 dashboard (ms) | Lỗi |
|---|---:|---:|---:|---:|
| Danh sách sản phẩm | 73 | 80,48 | 121,90 | 0 |
| Tìm laptop | 68 | 74,88 | 165,55 | 0 |
| Lọc giá laptop | 64 | 59,72 | 91,75 | 0 |
| Chi tiết sản phẩm | 62 | 28,31 | 44,40 | 0 |
| **Tổng** | **267** | **61,96** | **107,80** | **0 (0%)** |

p99 tổng trên dashboard là 206,16 ms; phản hồi chậm nhất 215 ms; lưu lượng thực đo khoảng
1,494 yêu cầu/giây. Tất cả phản hồi là HTTP 200 và đều đạt assertions.
**Đạt cả hai ngưỡng đề xuất.**

Các percentile trong bảng dùng kết quả nội suy của dashboard JMeter.
Script tổng hợp JTL dùng nearest rank cho p95 tổng 103 ms và p99 tổng 202 ms;
khác biệt này là do phương pháp tính. Kết luận đạt ngưỡng không thay đổi.

## Lượt tải dồn và phục hồi

Chạy lượt chính thức khoảng 21:52:03–21:52:14, với 20 người dùng, ramp-up
1 giây, 5 vòng/người, 4 API/vòng; đặt nhịp mục tiêu cao 60.000 yêu cầu/phút
và thời lượng tối đa 30 giây. Đã gửi đủ **400 yêu cầu** trong 10,917 giây
tính từ mẫu đầu đến cuối, khoảng 36,64 yêu cầu/giây thực đo.

- 119 phản hồi HTTP 200, đạt kiểm tra dữ liệu.
- 281 phản hồi HTTP 429 do giới hạn tần suất.
- Không có HTTP 5xx, lỗi kết nối hay timeout trong lượt này.
- p95 tổng 969 ms; chậm nhất 1.412 ms, bao gồm cả các phản hồi bị từ chối.

Dashboard tải dồn hiển thị tỷ lệ lỗi 70,25% vì assertion yêu cầu HTTP 200
đánh dấu các phản hồi 429 là lỗi. Đây là các yêu cầu bị throttle, phải tách
khỏi lỗi máy chủ; không dùng kết quả này để kết luận hệ thống đáp ứng tải
400 yêu cầu thành công. Hạn mức dùng chung và các lượt gọi trước có ảnh hưởng
đến số yêu cầu được chấp nhận, nên không yêu cầu đúng 120 phản hồi thành công.

Một yêu cầu kiểm tra ngay sau tải dồn nhận HTTP 429, JSON có `code=throttled`
và header `Retry-After: 4`. Lần kiểm tra sau thời gian chờ nhận HTTP 200,
count vẫn là 264. JM-05 và JM-06 đạt trong phạm vi quan sát này.

Có một lượt hiệu chỉnh trước lượt chính thức: cấu hình timer bằng 0 làm
một thread kết thúc sớm, chỉ phát 380 mẫu. Lượt đó được giữ riêng trong
`burst.jtl` và `burst-report`, không dùng cho các con số tải dồn chính thức.
Hướng dẫn chạy lại sử dụng nhịp dương 60.000 để tránh trường hợp này.

## Kiểm tra dữ liệu và giới hạn kết luận

Đối chiếu số bản ghi và SHA-256 của dữ liệu ở 9 model: Product, ProductVariant,
Order, OrderItem, Coupon, CouponRedemption, InventoryBalance,
InventoryReservation, PaymentTransaction. Mốc đầu được chụp **trong lúc lượt
tải bình thường đang chạy**, trước các lượt tải dồn; mốc cuối chụp sau tải dồn.
Cả 9 model không thay đổi giữa hai mốc. Chỉ lưu số lượng và hash, không lưu
dữ liệu khách hàng thô. Kiểm tra này không bao phủ khoảng trước mốc chụp đầu.

Test chỉ đọc nên không có dữ liệu nghiệp vụ do test tạo ra cần rollback.
Chưa đo tải tối đa của máy chủ triển khai, tốc độ dựng giao diện, checkout,
callback thanh toán, chatbot, hoặc tranh chấp giao dịch tồn kho. Muốn đánh giá
các luồng đó cần các kịch bản riêng và dữ liệu kiểm thử có cơ chế dọn dẹp.

## Bằng chứng và cách chạy lại

Đọc `tests/jmeter/README.md` để chạy lại. Các bằng chứng của máy này nằm trong
`.runtime/jmeter/2026-11-21-catalog/` (thư mục được Git bỏ qua):

- `normal.jtl`, `normal.log`, `normal-report/index.html`: lượt 3 phút.
- `burst-final.jtl`, `burst-final.log`, `burst-final-report/index.html`: tải dồn chính thức.
- `summary.json`: thống kê đọc từ JTL; percentile dùng phương pháp nearest rank.
- `rate-limit-response-final.json`, `recovery.json`: phản hồi 429 và phục hồi.
- `db-during-normal.json`, `db-after.json`: đối chiếu dữ liệu.

Các dashboard được JMeter tạo thành công sau cả hai lượt chính thức. Log và
JTL gốc được giữ để đối chiếu. Muốn nộp bằng chứng cùng báo cáo, sao chép kèm
thư mục dashboard đầy đủ và JTL; các tệp `.runtime` không tự đi vào commit.
