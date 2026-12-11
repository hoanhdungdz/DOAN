# Đăng nhập Facebook

Đã tích hợp ngày 20/10/2026: đăng nhập/đăng ký khách hàng bằng Facebook, liên kết rõ ràng trong Hồ sơ cá nhân, phiên Django và gộp giỏ khách sau đăng nhập. Không thay đổi quyền nhân viên; tài khoản mới chỉ là khách hàng.

## Cấu hình local

Trong `be/.env` (không commit):

```dotenv
FACEBOOK_LOGIN_ENABLED=true
FACEBOOK_APP_ID=<App ID của ứng dụng Meta>
FACEBOOK_APP_SECRET=<App Secret, chỉ đặt ở backend>
FACEBOOK_REDIRECT_URI=http://localhost:5173/api/v1/auth/facebook/callback/
FACEBOOK_REDIRECT_URIS=http://localhost:5173/api/v1/auth/facebook/callback/,http://127.0.0.1:5173/api/v1/auth/facebook/callback/
FACEBOOK_GRAPH_VERSION=v25.0
```

Chạy migration `python manage.py migrate` từ `be` khi cài mới, rồi khởi động lại backend. `FACEBOOK_REDIRECT_URIS` là danh sách callback được phép; bỏ trống thì dùng `FACEBOOK_REDIRECT_URI` để tương thích cấu hình cũ. Với danh sách local ở trên, có thể mở `http://localhost:5173/login` hoặc `http://127.0.0.1:5173/login`. Backend chọn callback có cùng scheme, hostname và cổng với địa chỉ đang mở; địa chỉ ngoài danh sách bị từ chối trước khi tạo state.

`127.0.0.1` và `localhost` có cookie riêng. Mỗi lượt đăng nhập phải bắt đầu và kết thúc trên cùng một địa chỉ; backend không đổi host để né lỗi callback và không chấp nhận state từ host khác, kể cả khi cả hai đều nằm trong danh sách. Khi triển khai HTTPS, cập nhật danh sách URI và cấu hình host/proxy/trusted origins phù hợp; production chỉ dùng HTTPS. URI dùng trên Meta phải khớp chính xác URI backend, cả dấu `/` cuối.

Meta Dashboard → trường hợp sử dụng Facebook Login → Cài đặt: bật Client OAuth, Web OAuth, HTTPS, Strict Mode; dùng luồng redirect nên không cần JavaScript SDK. Đăng ký từng URI trong danh sách backend ở Valid OAuth Redirect URIs. Thêm một URI vào `.env` không tự đăng ký URI đó trên Meta. Nếu Meta thông báo localhost được cho phép tự động ở chế độ phát triển và không cần thêm, làm theo thông báo đó. Nếu chưa đăng ký được `127.0.0.1`, dùng `http://localhost:5173/login` để giữ nguyên callback đã được cấu hình. Không tắt HTTPS/Strict Mode để khắc phục lỗi. Website local chạy HTTP chỉ phục vụ thử nghiệm với loopback; nếu Meta yêu cầu HTTPS thì cần cấu hình địa chỉ HTTPS thật rồi cập nhật callback tương ứng.

Trong Quyền và tính năng, kiểm tra `public_profile` và `email`. Chạy thử bằng tài khoản có vai trò phù hợp trong ứng dụng Meta. Việc phát hành cho người dùng bên ngoài còn phụ thuộc các yêu cầu Meta hiển thị; code không tự công bố ứng dụng hay hoàn thành xét duyệt.

## Sửa lỗi Meta yêu cầu kết nối bảo mật bằng HTTPS tunnel

Áp dụng cho frontend Vite (`npm run dev:customer`) và Django chạy trên `127.0.0.1:8000`, không áp dụng cho `npm start` dùng frontend build. Giữ cả hai dịch vụ trên loopback. Không tắt Enforce HTTPS/Strict Mode và không đặt `allowedHosts: true`.

Từ thư mục dự án, người vận hành mở tunnel và giữ terminal chạy:

```powershell
.\.runtime\tools\cloudflared.exe tunnel --protocol http2 --url http://127.0.0.1:5173
```

Tunnel làm giao diện khách hàng truy cập được từ Internet. Copy origin HTTPS thực tế vừa được in ra (không có `/` cuối), rồi chạy trong terminal khác:

```powershell
.\.venv\Scripts\python.exe scripts\configure_facebook_https.py --origin https://TEN-MIEN-THUC-TE.trycloudflare.com
```

Helper chỉ sửa `DEV_PUBLIC_ORIGIN` trong `be/.env` và `fe/.env.local`, thêm callback mới vào `FACEBOOK_REDIRECT_URIS`, và bỏ callback của tunnel cũ do helper quản lý. Nó giữ nguyên App Secret, mật khẩu, các callback khác và không gọi Meta. Chạy lại helper khi tên miền tunnel đổi. Khởi động lại toàn bộ backend sau khi sửa `.env`, kể cả khi đang bật autoreload: tiến trình cha có thể giữ giá trị môi trường cũ. Vite thường tự nạp lại `fe/.env.local`; nếu chưa nạp thì khởi động lại frontend.

Đăng ký đúng callback helper in ra tại Meta Developer → ứng dụng Tech Retail → Facebook Login → Settings → Valid OAuth Redirect URIs, rồi lưu. Nếu giao diện dùng Use cases, mở trường hợp Facebook Login → Customize → Settings. Đăng nhập thử từ `https://TEN-MIEN-THUC-TE.trycloudflare.com/login`, không bắt đầu luồng từ localhost. Tài khoản thử phải có vai trò phù hợp nếu ứng dụng Meta đang ở chế độ phát triển.

Vite chỉ cho phép hostname tunnel đã cấu hình, xóa các header nhận diện proxy từ đầu vào và chỉ chuyển tiếp `X-Forwarded-Proto: https` cho đúng hostname đó với header scheme HTTPS. Middleware Django chỉ nhận scheme này khi peer là loopback và Host khớp tunnel; host khác không được nâng lên HTTPS. Khi bật tunnel, Django tắt DEBUG, thêm đúng host/origin vào allow-list và đặt Secure cho cookie phiên/CSRF trên phản hồi tunnel. Không cần cấu hình `SECURE_PROXY_SSL_HEADER` toàn cục cho luồng này.

Để ngừng dùng tunnel, đóng tiến trình cloudflared và chạy:

```powershell
.\.venv\Scripts\python.exe scripts\configure_facebook_https.py --disable
```

Xóa callback tunnel không còn dùng trong Meta. Quick Tunnel là địa chỉ tạm phục vụ thử nghiệm; triển khai lâu dài nên dùng tên miền HTTPS ổn định.

## HTTPS trực tiếp tại localhost:5173

Đã bổ sung chế độ `https://localhost:5173`, không cần tunnel. Chỉ hoạt động với frontend Vite; `npm start` hiện dùng server HTTP cho bản build. Chưa tự cài chứng chỉ hoặc thay cấu hình tunnel đang dùng. Người vận hành thực hiện các bước sau.

1. Cài mkcert từ gói WinGet `FiloSottile.mkcert`:

```powershell
winget install --id FiloSottile.mkcert --exact --source winget
```

2. Mở PowerShell mới sau khi cài để nhận PATH, vào thư mục dự án và tạo chứng chỉ:

```powershell
mkcert -install
New-Item -ItemType Directory -Force .runtime/local-https | Out-Null
mkcert -cert-file .runtime/local-https/localhost.pem -key-file .runtime/local-https/localhost-key.pem localhost 127.0.0.1 ::1
```

`mkcert -install` thêm CA phát triển vào kho chứng chỉ tin cậy của máy. Người vận hành tự xác nhận yêu cầu Windows nếu có. Không chia sẻ `rootCA-key.pem` hoặc các private key. Chứng chỉ/private key trong `.runtime` được Git bỏ qua.

3. Kích hoạt cấu hình đã chuẩn bị:

```powershell
.\.venv\Scripts\python.exe scripts/configure_facebook_https.py --origin https://localhost:5173
```

Helper kiểm tra hai file chứng chỉ có sẵn trước khi sửa cấu hình. Vite bật HTTPS trên đúng cổng 5173, chỉ nhận loopback và không tự chuyển sang cổng khác. Proxy nhận scheme HTTPS từ socket TLS thực tế, không tin header do client tự gửi. Django nhận đúng scheme qua proxy loopback, giữ callback/state và Secure cookie trên origin này. `localhost:5174` và các hostname khác không được hưởng chế độ local HTTPS.

Khởi động lại toàn bộ backend để nạp `.env` mới; Vite thường tự nạp lại. Chạy frontend bằng `npm run dev:customer`; backend dùng `.\.venv\Scripts\python.exe be/manage.py runserver 127.0.0.1:8000`. Không chạy trùng với dịch vụ đã chiếm các cổng này.

4. Thêm `https://localhost:5173/api/v1/auth/facebook/callback/` vào Meta → Facebook Login → Settings → Valid OAuth Redirect URIs rồi lưu. Mở `https://localhost:5173/login` và thử đăng nhập Facebook mới. Nếu trình duyệt còn cảnh báo chứng chỉ, kiểm tra bước mkcert và khởi động lại trình duyệt; không bỏ qua cảnh báo. Tài khoản thử cần vai trò phù hợp với chế độ phát triển của app Meta.

Tài liệu: [mkcert](https://github.com/FiloSottile/mkcert), [Vite HTTPS](https://vite.dev/config/server-options#server-https).

Nếu địa chỉ muốn sử dụng là `127.0.0.1:5173`, chứng chỉ ở bước 2 đã có SAN cho IP đó. Dùng `--origin https://127.0.0.1:5173` ở bước 3 và đăng ký chính xác `https://127.0.0.1:5173/api/v1/auth/facebook/callback/` trên Meta. Mở `https://127.0.0.1:5173/login`. Không tráo `localhost`/IP giữa một lượt đăng nhập vì cookie và state ràng buộc origin riêng. Đã áp dụng cấu hình IP vào môi trường local, kiểm tra TLS bằng kho tin cậy Windows và xác minh hostname bình thường: trang login/CSRF/POST Facebook start trả 200, callback giữ nguyên HTTPS + IP + cổng 5173, cookie có Secure. Chưa xác minh tài khoản Facebook thật ở callback IP mới; người vận hành cần thêm URI đó trên Meta.

## Hành vi tài khoản

- Chỉ nhận authorization code; backend đổi code, kiểm tra token qua `debug_token` (is_valid, app_id, USER, user_id, hạn token/quyền dữ liệu), lấy `id,name,email` qua Graph API và đối chiếu subject. Có timeout, TLS mặc định, không theo redirect ở request provider; App Secret và token không gửi về frontend hay lưu database.
- State ngẫu nhiên chỉ lưu SHA-256 trong MySQL, dùng một lần trong 5 phút, khóa hàng khi nhận callback. Ràng buộc phiên trình duyệt, tài khoản khởi tạo và URI; POST start được bảo vệ CSRF. Query callback bị che trong log Django.
- Facebook đã liên kết: đăng nhập lại đúng user bằng app-scoped ID, kể cả khi thiếu/đổi email. Không tự nối hai tài khoản theo email.
- Email trùng: đăng nhập tài khoản hiện có bằng mật khẩu hoặc Google, vào Hồ sơ → Liên kết tài khoản Facebook. Giữ nguyên Customer/đơn hàng. Liên kết không thể chiếm identity của người khác hoặc thay Facebook đã liên kết.
- Facebook không cung cấp email: chưa tạo tài khoản mới; hướng dẫn đăng ký/đăng nhập bằng email rồi liên kết Facebook. Không tạo email giả.
- Hủy/timeout/state sai/token không hợp lệ: không đăng nhập, hiển thị lỗi tiếng Việt và cho thử lại. Redirect `next` chỉ chấp nhận các trang nội bộ đã cho phép.

API: `POST /api/v1/auth/facebook/start/` với `{next, link_account}`, `GET /api/v1/auth/facebook/callback/` do Meta gọi. `/features/` cung cấp `facebook_login`, `/auth/me/` có `facebook_linked`. Trang hoàn tất `/auth/facebook/complete` phải có phiên backend thật mới tiếp tục; URL thành công riêng lẻ không đăng nhập được.

## Xác minh

Sửa hai nút OAuth biến mất trên Chrome sau khi bật HTTPS local (11/12/2026):

- Tái hiện trên Chrome: `/api/v1/features/` và `/api/v1/auth/me/` trả 400. Thử cùng URL bằng HTTP/1.1 trả 200, nhưng HTTP/2 trả 400 `HTTPS tunnel required.`. HTTP/2 dùng `:authority` trong khi proxy chỉ đọc `Host`, nên bỏ mất scheme HTTPS.
- Proxy hiện đọc `Host` hoặc `:authority`, từ chối khi hai giá trị mâu thuẫn, đặt Host upstream đúng origin và chỉ nhận HTTPS local từ socket TLS. Kiểm tra HTTP/2 thật sau sửa trả 200 với cả hai provider bật. Xác nhận trên Chrome: cả nút Google và Facebook hiển thị.
- Giao diện có trạng thái đang tải và nút thử lại khi tải cấu hình lỗi; provider bị tắt vẫn không hiển thị nút đăng nhập. **18/18** kiểm thử UI Google/Facebook và **5/5** kiểm thử proxy đạt, gồm lỗi/phục hồi API và authority HTTP/2.
- Cấu hình local Google đã bổ sung `https://127.0.0.1:5173/api/v1/auth/google/callback/`. URI này cũng phải được đăng ký trên Google Cloud ở OAuth client đang dùng; thêm vào `.env` không tự đăng ký với Google. Chưa hoàn tất cấp quyền bằng tài khoản Google thật trong lượt kiểm tra này.

Kiểm tra bổ sung HTTPS tunnel ngày 11/12/2026:

- **45/45** kiểm thử backend Facebook/Google và middleware tunnel đạt trên MySQL test riêng. Luồng tunnel dùng provider fixture kiểm tra HTTPS callback, CSRF, phiên khách hàng, Secure cookie và chống phát lại state.
- **3/3** kiểm thử Node đạt, gồm proxy Vite thực qua loopback: Host/HTTPS giữ đúng, forwarded header giả trên localhost bị bỏ, host ngoài danh sách trả 403.
- **2/2** kiểm thử helper đạt: thay/đổi/tắt tunnel giữ nguyên thông tin nhạy cảm và callback local; URL không hợp lệ không sửa file.
- Frontend build, Ruff check/format và `git diff --check` đạt. POST start trên localhost/127.0.0.1 vẫn trả 200; hai state dùng kiểm tra đã được dọn đúng theo hash.
- Lệnh mở cloudflared tự động bị hệ thống phê duyệt từ chối (`blocked by policy`), kể cả sau khi người vận hành đồng ý. Sau đó người vận hành tự mở tunnel và cung cấp URL HTTPS thực. Đã áp dụng helper vào cấu hình local, kiểm tra qua Internet: `/login`, CSRF và POST Facebook start đều trả 200; authorization URL trỏ `www.facebook.com` với callback đúng origin HTTPS; cookie phiên/CSRF có Secure. State duy nhất tạo khi kiểm tra đã được dọn theo hash. Chưa xác minh đăng nhập Facebook thật thành công; cần đăng ký callback đang dùng trên Meta rồi người dùng hoàn tất đăng nhập/cấp quyền.

Kiểm tra sửa callback ngày 11/12/2026:

- Tái hiện trên website local: mở `127.0.0.1:5173` với cấu hình cũ chỉ có callback `localhost` trả HTTP 503, mã `FACEBOOK_CALLBACK_NOT_CONFIGURED`.
- Sau khi thêm danh sách callback và nạp lại cấu hình, POST start thực qua frontend ở cả `localhost:5173` và `127.0.0.1:5173` trả HTTP 200, tạo URL Facebook với callback giữ nguyên origin tương ứng. Hai bản ghi state tạo riêng cho lượt kiểm tra đã được dọn bằng đúng hash của chúng.
- `manage.py test tests.test_facebook_login tests.test_google_login --noinput --verbosity 1`: **40/40 PASS** trên MySQL test riêng. Bao gồm callback theo từng origin, đổi host giữa luồng, callback bị thu hồi, hostname/cổng ngoài danh sách, URI không hợp lệ, HTTPS production và chống phát lại.
- Django `check`, Ruff check/format và `git diff --check` đạt. Provider trong kiểm thử callback được thay bằng fixture; chưa dùng tài khoản Facebook thật để hoàn tất cấp quyền trong lượt kiểm tra này. Danh sách callback ở backend không thay thế việc đăng ký URI trên Meta.

Kiểm thử HTTP provider trong backend dùng response fixture tại ranh giới mạng, không giả đăng nhập thành công trong ứng dụng. Kiểm thử kiểm tra app ID, expiry, subject, state/replay/session/CSRF, trùng email, liên kết và quyền. Đăng nhập/cấp quyền bằng Facebook thật cần người dùng tự hoàn tất trên Meta; chưa có kết quả thật thì không coi là đã kiểm chứng trao đổi code với provider.

Kiểm tra trình duyệt ngày 20/10/2026: nút Facebook hiển thị cạnh Google ở localhost:5173/login; POST start thực tạo state và điều hướng www.facebook.com/v25.0/dialog/oauth với đúng App ID/callback. Meta trả trang chung “Sorry, something went wrong”; không có code callback, chưa xác định nguyên nhân từ thông báo này. Cần kiểm tra tiếp cấu hình ứng dụng Meta và thử bằng trình duyệt/tài khoản có vai trò trong app. Ảnh `.runtime/facebook-login-button.png`, `.runtime/facebook-provider-response.png`. Không nhập thông tin/cấp quyền bằng tài khoản Facebook thay người dùng.

Tài liệu provider: [Manual login flow](https://developers.facebook.com/docs/facebook-login/guides/advanced/manual-flow/), [token inspection](https://developers.facebook.com/docs/facebook-login/guides/access-tokens/debugging-and-error-handling/).
