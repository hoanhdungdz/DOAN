# Chạy ứng dụng với cấu hình chịu tải local

Từ `tech-retail-system`, cài đủ dependencies và để MySQL cấu hình trong
`be/.env` đang chạy. Dừng các server dev cũ nếu đang chiếm cổng 8000/5173/5174.

```powershell
.\.venv\Scripts\python.exe -m pip install -r be/requirements.lock.txt
npm start
```

`npm start` build cả hai frontend, rồi chạy:

- API Waitress tại `127.0.0.1:8000`, 16 luồng xử lý cố định.
- Khách hàng tại `http://localhost:5173`.
- Nhân viên tại `http://localhost:5174/login`.

Giữ terminal mở. Ctrl+C dừng các tiến trình ứng dụng do lệnh này tạo, không
dừng MySQL. Nếu đã build và không sửa giao diện, có thể dùng
`npm start -- --skip-build`. Khi sửa code để phát triển và cần HMR, vẫn dùng
`npm run dev`; không dùng dev server để đánh giá năng lực chịu tải.

## Những thay đổi

`be/run_wsgi.py` và `be/common/server.py` thay HTTP server phát triển bằng
Waitress. Số worker bị chặn ở mức cố định thay vì mở thêm một DB worker cho
mỗi kết nối. Kết nối MySQL được tái sử dụng tối đa 60 giây, có health check;
không tăng `max_connections` của MySQL. Mặc định trong `config/settings.py`
vẫn là `DB_CONN_MAX_AGE=0`; launcher này đặt giá trị 60 riêng cho tiến trình.

Waitress chỉ giữ tối đa 256 channel, để nằm dưới giới hạn FD của select trên
Windows; các kết nối khác chờ tại OS. Trên Windows, server dùng
`SOMAXCONN_HINT(4096)` ở lần listen đầu tiên. Chỉ tăng số backlog dương chưa
đủ trên máy đã đo: Windows có thể âm thầm giới hạn nó. Python socket.listen
không giữ số âm nên đoạn riêng cho Windows gọi Winsock bằng ctypes. Đây là
cấu hình của socket trong tiến trình, không sửa registry/cấu hình OS.
[Tài liệu Microsoft về listen và SOMAXCONN_HINT](https://learn.microsoft.com/en-us/windows/win32/api/winsock2/nf-winsock2-listen),
[tham số và hàng chờ Waitress](https://docs.pylonsproject.org/projects/waitress/en/stable/arguments.html).

`scripts/serve-built.mjs` nạp sẵn bản build vào bộ nhớ, nén Brotli/gzip một lần,
dùng ETag và cache dài hạn cho assets có hash. Hai worker frontend nhận kết
nối qua tiến trình điều phối để việc trả HTTP không chặn tiếp nhận tải dồn.
Proxy API có pool socket giới hạn; giữ Host, Origin, cookie, CSRF và các status
lỗi, không cache API. Các header proxy do browser tự gửi không được tin cậy.

Không giảm chi phí băm mật khẩu, tắt CSRF, nới throttle, sửa giới hạn MySQL,
thêm retry hay tăng timeout của bài JMeter để làm kết quả đẹp hơn. Throttle
vẫn được áp dụng; nhiều đăng nhập từ cùng một IP vẫn có thể nhận HTTP 429.

## Kết quả kiểm chứng ngày 21/11/2026

Cùng các JMX, 1.000 thread, ramp-up 0, một yêu cầu/thread, connect timeout
5 giây và response timeout 90 giây. Mỗi API user là một tài khoản test riêng.
Các request API đi trực tiếp vào backend isolated; chưa phải đo toàn bộ thao
tác trình duyệt qua proxy. IP mô phỏng chỉ được tin cậy ở server fixture local.

| Kịch bản | Trước: thành công/1.000 | Sau: thành công/1.000 | p95 sau |
|---|---:|---:|---:|
| Trang chủ | 672 | 1.000 | 515,95 ms |
| Đăng nhập | 151 | 1.000 | 38.114,75 ms |
| Đặt hàng | 83 | 1.000 | 26.270,70 ms |

Tỷ lệ lỗi của cả ba lượt sau là 0%. Không còn lỗi từ chối kết nối, timeout
hay DATABASE_BUSY trong các lượt này. Tuy vậy, **latency đăng nhập và đặt
hàng còn cao** khi tất cả yêu cầu đến cùng lúc. Kết quả chưa đạt mục tiêu
p95 đăng nhập ≤5 giây. Việc tiếp nhận đầy đủ công việc tạo hàng chờ dài hơn;
không so thời gian trung bình của lượt trước chủ yếu bị từ chối nhanh với
lượt sau xử lý toàn bộ để kết luận rằng API đã nhanh ở mọi mức tải.

Đăng nhập dùng hết CPU của máy 12 bộ xử lý logic trong đợt đo; đơn hàng cùng
một kho còn phải tuần tự hóa tại các khóa nghiệp vụ hiện có. Muốn p95 thấp
ở burst 1.000 cần phân tích thêm thời gian băm mật khẩu, truy vấn/khóa theo
từng bước và năng lực CPU; không bỏ các khóa bảo vệ tồn kho để đổi lấy tốc độ.
Chế độ local này không phải cấu hình triển khai Internet/TLS hoàn chỉnh.

Đã xác minh 1.000 đơn của 1.000 khách riêng: 2 dòng/đơn, tổng tiền đúng,
PENDING/UNPAID; on_hand 1.100 và reserved 1.000 ở mỗi sản phẩm test, khớp
reservation ACTIVE. Các bảng và tài khoản test tách khỏi dữ liệu thật.

Frontend build khách/admin đã qua kiểm tra build. Ba test Node xác minh SPA,
compression/cache/HEAD, chặn đọc ngoài thư mục build, và proxy giữ cookie,
CSRF, Host/Origin, status nghiệp vụ. Không chỉ kiểm tra HTTP 200.

Đã chạy thực tế `npm start -- --skip-build` với cấu hình ứng dụng gốc và kiểm
tra cả customer/staff: HTML 200, proxy API 200, đúng tên cookie CSRF riêng.
Đã dọn 53 bảng fixture và file CSV mật khẩu/session. Dữ liệu của 49 model gốc
khớp số bản ghi và SHA-256 trước test, kể cả sau kiểm tra lệnh khởi động.
Các tiến trình phục vụ test đã dừng; MySQL vẫn được giữ nguyên.

Bằng chứng sau sửa: `.runtime/jmeter/performance-fixed-20261121/final2/` có
JTL/log, bốn dashboard HTML, `summary.json`, `summary-report.csv` và đối chiếu DB.
Kết quả trước sửa: `.runtime/jmeter/video-demo-20261121-v3/`.
Các lượt hiệu chỉnh ở thư mục cha và `final/` được giữ riêng, không cộng vào
kết quả sau sửa. Bằng chứng raw thuộc `.runtime/` nên không tự được đưa lên Git.

Để lặp lại với dữ liệu tách biệt, làm theo `tests/jmeter/VIDEO_DEMO.md` và
thêm `--server waitress` khi chạy `video_fixture.py serve`. Frontend thay Vite
bằng `node scripts/serve-built.mjs --root fe/dist --port 5173 --upstream http://127.0.0.1:8002`.
