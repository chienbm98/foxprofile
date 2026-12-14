# Changelog

Định dạng theo [Keep a Changelog](https://keepachangelog.com/vi/1.1.0/); phiên bản theo [Semantic Versioning](https://semver.org/lang/vi/).

## [Unreleased]

## [2.6.0] - 2026-12-14

### Sửa
- Chrome engine: gỡ được danh sách `--disable-features` của Playwright 1.53 trở lên. Playwright đổi cách khai báo danh sách (thành hàm, rồi nằm trong `coreBundle.js`) nên bộ đọc cũ trả về rỗng và cờ này lọt qua: fingerprint.com gọi trình duyệt là "bad bot (chromium_automation)" ở mọi lượt chạy, và tắt lưu trữ phân vùng bên thứ ba, nâng cấp HTTPS. Bộ đọc nay hiểu các dạng đã biết; đọc không được thì engine ghi đè bằng `--disable-features=` rỗng và báo cảnh báo thay vì âm thầm để lọt. Test đọc thẳng driver Playwright đang cài (không cần browser) nên lần sau Playwright đổi định dạng là CI đỏ. Ghim `playwright>=1.53,<1.63` trong `requirements.txt`.
- Chrome engine, headless trên macOS: bỏ `--use-angle` rỗng của Playwright (làm tắt GPU: không WebGL/WebGPU, canvas vẽ bằng phần mềm, probe báo `webgl_unavailable`) và `--enable-use-zoom-for-dsf=false`; dùng `--use-angle=metal`. Canvas của cùng một profile nay giống nhau giữa chạy có cửa sổ và headless; fingerprint.com không còn báo máy ảo ở headless.
- Chrome engine, locale qua proxy: IP của quốc gia có một ngôn ngữ chiếm ít nhất nửa dân số lấy ngôn ngữ đó ở lần chọn đầu (IP Mỹ → `en-US`, trước đây khoảng 1/11 lần ra `es-US`), cả Camoufox lẫn Chrome. Vẫn chọn một lần theo quốc gia rồi giữ; profile đã có `geo_locale.json` giữ nguyên.

### Thay đổi
- Chrome engine, persona macOS: có màn hình Retina riêng (kích thước kiểu MacBook, thanh menu, DPR 2) lưu trong `chrome_persona.json`; persona cũ chưa có các trường này nhận màn hình suy ra từ seed của nó. Headless khai đúng màn hình đó, kèm vùng làm việc (`availHeight` không còn bằng `height`; persona Windows trừ taskbar 40px); có cửa sổ thì ép DPR 2 (kích thước vẫn là của màn hình thật, vì fork bỏ qua `--screen-info` khi có cửa sổ).
- Chrome engine, proxy bridge loopback chỉ phục vụ kết nối từ tiến trình chạy engine và tiến trình con của nó (trình duyệt), nhận ra qua cổng nguồn của socket bằng `psutil`; chương trình khác trên máy không mượn được proxy của profile đang mở nữa. Không nhận ra được chính mình lúc khởi động thì bỏ kiểm tra và cảnh báo; `ChromeEngine(restrict_bridge=False)` để tắt. Thêm phụ thuộc `psutil>=5.9`.
- `probe.check()` báo thêm ở mức cảnh báo: `measureText` ≈ 0, WebGPU lộ GPU thật, giọng đọc của máy chủ, font lõi thiếu hoặc của hệ điều hành khác, Widevine, `availHeight` bằng `height`; và lỗi `device_pixel_ratio` khi lệch persona. `python -m chrome_engine probe` in riêng "known limit" và chỉ thoát mã 1 khi có lỗi.

### Tài liệu
- `chrome_engine/README.md`, `README.md`, `README.vi.md`: cập nhật Giới hạn đã biết theo kết quả rà soát 11/12/2026 (headless không còn "0 issue" như cũ, `measureText`, WebGPU, giọng đọc, Visitor ID trùng khi chung IP → mỗi profile một proxy, trên Mac chỉ dùng persona macOS) và bảng kết quả đo trước/sau.

### Phụ thuộc
- Ghim `camoufox[geoip]>=0.5.9,<0.5.11`. Bản 0.5.11 (chỉ cài được trên Python 3.11 trở lên) chuyển thành lớp vỏ của gói mới `camoucore`, đổi cấu trúc module nên FoxProfile không chạy được (`No module named 'camoufox.virtdisplay'`), và bật mặc định telemetry gửi thống kê anti-bot kèm tên miền nhà cung cấp proxy về server của Camoufox.

## [2.5.0] - 2026-11-25

### Thêm
- App desktop và web panel có thêm link "Buy me a coffee" ở cuối thanh bên cùng dòng phiên bản, bản quyền và giấy phép (bấm vào mở trang GitHub). Đây chỉ là link, không tải gì từ mạng cho tới khi người dùng bấm. Khi khởi động, server mode và app desktop in thêm một dòng link ủng hộ.

## [2.4.1] - 2026-11-18

### Sửa
- CI: kiểm tra timezone của Chrome engine không còn báo sai khi hệ điều hành dùng tz database mới (Linux gần đây đã bỏ các tên cũ như `Asia/Saigon`, `Asia/Calcutta`, `Europe/Kiev`). Các tên cũ được quy về tên chuẩn trước khi so sánh, không còn phụ thuộc hệ thống còn giữ tên cũ hay không.

### Phụ thuộc
- Nâng `camoufox` lên `>=0.5.9`, `tzdata` lên `>=2026.6`; `flet` lên `>=1.1.2` (đã chạy thử app desktop với bản mới). Dev: `pytest` `>=9.2.0`, `ruff` `>=0.17.4`.

## [2.4.0] - 2026-10-30

### Thay đổi
- Engine Chrome không còn là thử nghiệm: bỏ nhãn "experimental"/"thử nghiệm" trong app, web panel, API và MCP. README có mục "Giới hạn đã biết" (font lấy từ máy, kích thước màn hình thật khi chạy có cửa sổ, không có Widevine, ghim bản 148, WebRTC khi có proxy).
- Locale tự động được chọn một lần cho mỗi quốc gia rồi giữ cố định theo profile (file `geo_locale.json` trong thư mục profile), trên cả Camoufox và Chrome. Trước đây locale bị chọn lại ngẫu nhiên ở mỗi lần mở, nên cùng một tài khoản có thể hôm nay là `en-US`, hôm sau là `es-US`. Locale này đi kèm khi xuất profile và bị xoá khi tạo fingerprint mới.
- Kiểm tra IP không còn cảnh báo "locale ngẫu nhiên"; khi kiểm tra theo profile (`/profiles/{name}/ip-check`, MCP `check_profile_ip`) kết quả hiện locale mà profile đang giữ.
- Ngôn ngữ giao diện mặc định của app desktop và web panel là English; đặt `FOXPROFILE_LANG=vi` (hoặc bấm "Tiếng Việt" trong app) để dùng tiếng Việt.

### Sửa
- App desktop: nút "Launch" không còn bị gãy chữ thành hai dòng khi dùng giao diện English.
- Proxy dạng `host:port:user:pass` có `@` hoặc `:` trong mật khẩu không còn bị bỏ qua (trước đây profile mở mà không qua proxy). Chấp nhận proxy IPv6 dạng `[2001:db8::1]`; host proxy tối đa 253 ký tự.
- Tên profile không phân biệt hoa thường: "Demo" và "demo" không còn tạo được hai profile dùng chung một thư mục dữ liệu trên Windows/macOS. Đổi tên chỉ khác hoa thường vẫn giữ nguyên dữ liệu; tên chứa ký tự điều khiển bị từ chối.
- Đổi tên profile sang tên có thư mục dữ liệu sót lại trả về lỗi 409 thay vì làm hỏng danh sách profile. `profiles.json` được ghi nguyên tử, và các thao tác đồng thời (API, MCP, app) không còn ghi đè lẫn nhau, gây lỗi 500 hay xoá nhầm thư mục của profile vừa tạo lại.
- Proxy không vào được mạng báo lỗi dễ hiểu ("no internet connection through proxy host:port") thay vì chuỗi lỗi nội bộ; chi tiết vẫn có trong log.
- MCP `update_profile(proxy="")` xoá được proxy.
- Điều khiển trang từ chối cả scheme bị mã hoá phần trăm (`%66ile:`) và URL hỏng như `[::1`.
- Web panel: xác nhận "New fingerprint" không còn đóng luôn hộp thoại cookie; Esc đóng màn hình xem trực tiếp và đúng hộp thoại trên cùng; hiện lỗi kèm nút Thử lại khi không kết nối được server thay vì trang trắng; nút Lưu và các thao tác cookie bị khoá khi đang chạy; lỗi 422 hiển thị dễ đọc.
- App desktop: hỏi xác nhận trước khi tạo fingerprint mới; ô chọn ở tiêu đề bảng không còn bỏ chọn các profile ở trang khác; rail hiện số profile và số trình duyệt đang chạy; hộp thoại xoá nói rõ cookie và dữ liệu sẽ mất vĩnh viễn.

## [2.3.1] - 2026-10-09

### Sửa
- Web panel: bảng profile không còn tràn mất cột thao tác (Mở/Dừng) khi cửa sổ trình duyệt hẹp hơn khoảng 1460px; bảng giờ đổi bố cục theo bề rộng thực của chính nó.
- Profile không còn kẹt ở trạng thái "Đang mở" trên app desktop khi cùng lúc được mở qua API hoặc MCP; hai lệnh mở đồng thời cho cùng một profile không còn khởi chạy hai trình duyệt.

## [2.3.0] - 2026-10-09

### Thay đổi
- Thiết kế lại giao diện app desktop và web panel theo một hệ thống chung (xem `DESIGN.md`): nền giấy sáng, rail xanh, bảng profile thẳng cột với cột Thiết bị / Proxy / Timezone · Locale, và "dấu" trạng thái (đang chạy, đang mở, lỗi) phân biệt bằng cả hình dạng lẫn màu. Font Be Vietnam Pro và JetBrains Mono được đóng gói sẵn (OFL), chạy được không cần mạng.
- Thêm bộ lọc profile kèm số đếm (tất cả, đang chạy, có/không proxy, engine Chrome) trên cả hai giao diện; web panel có thêm thao tác hàng loạt và hộp thoại xác nhận riêng; app desktop đổi được Tiếng Việt / English ngay khi đang chạy.
- Thuật ngữ chuyên ngành giữ tiếng Anh trong giao diện tiếng Việt (fingerprint, engine, timezone, locale).

### Thêm
- Nhân **Chrome (thử nghiệm)** bên cạnh Camoufox, dựa trên fingerprint-chromium: chọn khi tạo profile trên app, web panel, REST API (`"engine": "chrome"`) và MCP (`create_profile(engine="chrome")`). Nhân cố định sau khi tạo. Cookie, fingerprint, điều khiển trang, mở lại tab và Kiểm tra IP dùng được như profile Camoufox. Bản trình duyệt được tự tải ở nền khi tạo profile Chrome đầu tiên, hoặc lúc mở profile nếu chưa có (cũng tải tay được bằng `python -m chrome_engine fetch`).
- Proxy dạng `host:port:user:pass` (định dạng thường gặp của nhà bán proxy) được chấp nhận ở mọi nơi nhập proxy, kể cả có tiền tố `socks5://`.
- Mở lại các tab đang mở khi profile được dừng (lưu vào `camoufox_data/<profile>/tabs.json` mỗi 2 giây khi tab thay đổi, chỉ `http`/`https`, tối đa 30 tab). Tắt bằng `FOXPROFILE_RESTORE_TABS=false`.

### Sửa
- Rò rỉ DNS khi dùng proxy `socks5://`/`socks4://`: việc tra IP đi ra lúc mở profile và nút **Kiểm tra IP** từng phân giải tên miền bằng DNS của máy (lộ nhà mạng thật). Nay chuyển sang `socks5h://`/`socks4a://` để proxy phân giải. Bản thân trình duyệt không bị ảnh hưởng.
- Chế độ `HEADLESS=virtual` (server Linux) không còn bỏ sót tiến trình Xvfb khi profile mở lỗi (ví dụ proxy không vào được) hoặc khi runner bị kill cứng/crash. Runner tự quản lý màn hình ảo và ghi lại Xvfb nó đã bật (theo PID và thời điểm khởi động, trong thư mục tạm riêng của user) để launcher, hoặc lần mở sau, tắt đúng Xvfb đó.

## [2.2.0] - 2026-10-08

### Thêm
- Đặt cố định múi giờ (IANA) và ngôn ngữ (`vi-VN`) cho từng profile; để trống vẫn tự động theo IP.
- Nút **Kiểm tra IP**: đối chiếu IP đi ra với Cloudflare, ipinfo và ip-api, cảnh báo lệch quốc gia/múi giờ, IP datacenter, proxy dual-stack và ngôn ngữ ngẫu nhiên. Có trên app, web panel, REST API (`GET /profiles/{name}/ip-check`, `POST /proxy/geo-check`) và MCP (`check_profile_ip`).
- Hướng dẫn triển khai lên server Linux (`docs/DEPLOY.md`, `deploy/`) và các script e2e thủ công (`tests/e2e/`).

## [2.1.0] - 2026-10-08

### Thêm
- MCP server (27 tool) cho AI agent, qua stdio và qua HTTP tại `/mcp`.
- Web panel có token bảo vệ, xem và điều khiển màn hình trình duyệt từ xa.
- Server mode chạy ẩn trình duyệt (`python -m src.server`).
- Hộp thoại hướng dẫn kết nối MCP cho Claude Code, Cursor, VS Code và Claude Desktop.

### Sửa
- Server mode đọc đúng `FOXPROFILE_HEADLESS` từ `.env`.

## [2.0.0] - 2026-10-08

Phát hành đầu tiên của FoxProfile: vân tay cố định theo profile, proxy riêng, xuất/nhập cookie (JSON và Netscape), REST API, giao diện tiếng Việt/tiếng Anh.

[Unreleased]: https://github.com/chienbm98/foxprofile/compare/v2.6.0...HEAD
[2.6.0]: https://github.com/chienbm98/foxprofile/compare/v2.5.0...v2.6.0
[2.5.0]: https://github.com/chienbm98/foxprofile/compare/v2.4.1...v2.5.0
[2.4.1]: https://github.com/chienbm98/foxprofile/compare/v2.4.0...v2.4.1
[2.4.0]: https://github.com/chienbm98/foxprofile/compare/v2.3.1...v2.4.0
[2.3.1]: https://github.com/chienbm98/foxprofile/compare/v2.3.0...v2.3.1
[2.3.0]: https://github.com/chienbm98/foxprofile/compare/v2.2.0...v2.3.0
[2.2.0]: https://github.com/chienbm98/foxprofile/compare/v2.1.0...v2.2.0
[2.1.0]: https://github.com/chienbm98/foxprofile/compare/v2.0.0...v2.1.0
[2.0.0]: https://github.com/chienbm98/foxprofile/releases/tag/v2.0.0
