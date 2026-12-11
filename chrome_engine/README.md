# Chrome engine

Engine trình duyệt thứ hai cho FoxProfile, chạy song song với Camoufox: một bản Chromium đã vá sẵn để giả fingerprint ngay trong C++ ([fingerprint-chromium](https://github.com/adryfish/fingerprint-chromium), BSD-3, dựa trên ungoogled-chromium). Engine không tự build Chromium. Nó tải một bản build đã ghim checksum rồi thêm những phần mà fork chưa có.

Engine đã được nối vào FoxProfile: profile có trường `engine` (`camoufox` hoặc `chrome`, cố định sau khi tạo). `BrowserLauncher` chạy `python -m chrome_engine.runner` cho profile Chrome (cùng protocol với runner Camoufox), cookie đi qua `cookie_tool.py` với engine `chrome`, và vân tay của profile Chrome là `chrome_persona.json`.

## Cài và dùng

```bash
python -m chrome_engine fetch            # tải ~190 MB, kiểm SHA-256, giải nén vào cache
python -m chrome_engine info             # đường dẫn đã cài
python -m chrome_engine probe data/alice --timezone Asia/Ho_Chi_Minh --locale vi-VN
python -m chrome_engine open  data/alice --proxy "socks5://user:pass@host:1080" --url https://example.com
```

Thư mục cache mặc định là `%LOCALAPPDATA%\foxprofile\chrome`, `~/Library/Caches/foxprofile/chrome` hoặc `~/.cache/foxprofile/chrome`. Đặt `FOXPROFILE_CHROME_HOME` để đổi.

```python
from chrome_engine import ChromeEngine

async with ChromeEngine("data/alice", proxy="http://u:p@1.2.3.4:8080") as context:
    page = context.pages[0]
    await page.goto("https://example.com")
```

`context` là một `BrowserContext` Playwright bình thường. Runner cho FoxProfile:

```bash
python -m chrome_engine.runner <tên> <proxy|None> <windows|macos|linux> [timezone] [locale]
# in ra CONTROL:<port>:<token>, BROWSER_STARTED, BROWSER_CLOSED / LAUNCH_FAILED: ...
```

## Engine thêm gì vào fork

| Vấn đề của fork / Playwright | Cách engine xử lý | File |
|---|---|---|
| Bản 150.0.7871.186 crash renderer khi vẽ emoji lên canvas (đo được ~50% số lần mở) | Ghim bản 148.0.7778.215 (16/16 lần không crash), có test hồi quy | `release.py` |
| Không có danh tính cố định theo profile | Persona (seed, OS, phiên bản OS, brand, số nhân, timezone, locale) lưu `chrome_persona.json` | `persona.py` |
| `--proxy-server` không nhận mật khẩu, không hỗ trợ SOCKS5 có auth | Proxy bridge trên loopback, chuyển qua upstream HTTP/HTTPS/SOCKS5 có auth; tên miền gửi cho proxy, không phân giải tại máy (không rò DNS) | `proxy_bridge.py` |
| Timezone/locale không theo IP proxy | Tra IP thoát qua bridge, dùng GeoIP của Camoufox; tra thất bại thì **từ chối mở** (thay vì lộ timezone máy thật) | `geo.py`, `engine.py` |
| Playwright thêm các switch mà trang web đo được (`--enable-automation`, `--disable-popup-blocking`, `--hide-scrollbars`, `--force-color-profile=srgb`, tắt bfcache, tắt throttling, `--no-sandbox`, tắt storage partitioning…) | Bỏ chọn lọc, gồm cả đúng chuỗi `--disable-features` đọc từ driver Playwright đang cài. Bộ đọc hiểu dạng mảng (Playwright 1.62, driver nằm trong `lib/coreBundle.js`), dạng hàm `(assistantMode) => [...]` (1.53) và mục có điều kiện (đã chạy trên cả hai); **không đọc được thì engine ghi đè bằng `--disable-features=` rỗng** (Chromium giữ giá trị cuối của một switch lặp) và báo cảnh báo, không bao giờ để danh sách của Playwright lọt qua. Playwright được ghim `>=1.53,<1.63`; test đọc driver đang cài (không cần browser) nên đổi định dạng là CI đỏ | `engine.py` |
| Headless trên macOS: Playwright truyền `--use-angle` rỗng (tắt GPU: không WebGL/WebGPU, canvas vẽ bằng phần mềm, khác canvas của chính profile đó lúc chạy có cửa sổ) và `--enable-use-zoom-for-dsf=false` (Chrome thật không có, làm `screenX/Y` lệch) | Bỏ cả hai; headless trên macOS truyền `--use-angle=metal`. Windows/Linux giữ backend mặc định của Chromium (Playwright không đụng tới) | `engine.py` |
| Headless báo màn hình 800x600, scrollbar 0px, `availHeight` = `height` | `--screen-info`/`--window-size` cho cả màn hình lẫn vùng làm việc (thanh menu macOS, taskbar Windows 40px); giữ scrollbar | `engine.py` |
| Persona macOS luôn báo DPR 1 hoặc lấy màn hình thật của máy (trùng giữa các profile) | Persona macOS mang màn hình Retina riêng (kích thước kiểu MacBook, thanh menu, DPR 2) lưu trong `chrome_persona.json`; headless khai đúng màn hình đó, có cửa sổ thì ép DPR 2 (kích thước vẫn là màn hình thật, fork bỏ qua `--screen-info` khi có cửa sổ) | `persona.py`, `engine.py` |
| Proxy bridge nghe loopback không mật khẩu: chương trình khác trên máy dùng ké proxy của profile | Bridge chỉ phục vụ kết nối đến từ tiến trình chạy engine hoặc con cháu của nó (trình duyệt), nhận ra bằng cổng nguồn của socket (psutil); lạ thì đóng không trả lời | `proxy_bridge.py` |
| GeoIP của Camoufox chọn ngôn ngữ ngẫu nhiên theo số người nói (IP Mỹ ra `es-US` ~1/11 lần) | Quốc gia có một ngôn ngữ chiếm ≥ 50% dân số thì lấy ngôn ngữ đó (US → `en-US`); không có thì giữ kết quả bốc ngẫu nhiên. Vẫn "chọn một lần theo quốc gia rồi giữ"; dùng chung cho cả Camoufox lẫn Chrome | `geo.py` |
| WebRTC: fork chặn hết UDP; nếu mở lại thì lộ IP LAN (fork không che bằng mDNS) | Có proxy: chặn UDP. Không proxy: chỉ lộ IP public (`default_public_interface_only`), không bao giờ lộ IP LAN | `engine.py` |
| Persona OS khác host tự mâu thuẫn | Bảng tương thích; persona Linux trên host Windows hoặc macOS bị từ chối (WebGL vẫn báo GPU thật của máy) | `persona.py` |
| Cần biết trang web thực sự thấy gì | Probe đọc từ window, worker, iframe, ServiceWorker, SharedWorker, header HTTP; `check()` liệt kê mọi chỗ lệch. Lệch do cấu hình là **lỗi** (`probe.errors`); giới hạn của bản fork (measureText, WebGPU, giọng đọc, font, Widevine, vùng làm việc) là **cảnh báo** (`probe.warnings`), CLI in riêng và không làm `probe` thoát mã 1 | `probe.py` |

## Tương thích persona ↔ máy chủ

| Máy chủ \ Persona | Windows | macOS | Linux |
|---|---|---|---|
| Windows | ok | cảnh báo: font Windows lộ qua đo font | **từ chối**: WebGL báo Direct3D 11 |
| Linux | cảnh báo: font Linux | cảnh báo: font Linux | ok |
| macOS | cảnh báo, **nên tránh**: font, WebGPU và giọng đọc của Mac lộ, scrollbar overlay 0px; fingerprint.com chấm VM/thiết bị hiếm | ok | **từ chối**: WebGL báo GPU Apple thật |

Hàng Windows và macOS được đo trực tiếp; hàng Linux là suy luận và chưa kiểm chứng.

Bản macOS của fork chỉ có arm64: Mac Intel không được hỗ trợ (`fetch` báo lỗi thay vì tải về một bản không chạy được). Python x86_64 chạy qua Rosetta trên Mac Apple Silicon vẫn được nhận là arm64.

## Rà soát và sửa (2026-12-12, macOS 15.3, Apple M1 Pro, Playwright 1.53.0 và 1.62.0)

Một lượt rà soát với persona macOS (không proxy) tìm ra ba chỗ hở sửa được bằng cấu hình, không cần build lại Chromium: engine không gỡ được `--disable-features` của Playwright 1.53 (fingerprint.com gọi là "bad bot"), headless trên macOS bị tắt GPU, và persona macOS lộ màn hình thật của máy. Đã sửa cả ba; đo lại với cùng persona (seed cố định), profile tạm, một trình duyệt một lúc:

| Chỉ số | Trước | Sau |
|---|---|---|
| fingerprint.com demo, Bot (có cửa sổ / headless) | **bad bot** (`chromium_automation`) / bad bot | **not detected** / not detected |
| fingerprint.com, Virtual Machine (headless) | Yes | No |
| fingerprint.com, Suspect Score (có cửa sổ / headless) | 21 / 32 | 11 / 17 |
| fingerprint.com, Browser Tampering | Yes | Yes (không đổi: nhiễu canvas/audio cộng với `measureText`) |
| sannysoft, headless | 2 dòng WebGL đỏ ("no webgl context") | pass hết |
| CreepJS "like headless" (có cửa sổ / headless) | 31% / 44% | 31% / 31% |
| CreepJS `textMetrics` | −8.8e-8 | −8.8e-8 (lỗi của fork, chưa sửa) |
| BrowserScan, Bot Detection | Normal | Normal |
| BrowserScan, điểm | 90% / 90% | 90% / 90% (không đổi) |
| `probe`, headless, persona macOS | 1 lỗi `webgl_unavailable` | 0 lỗi, 2 cảnh báo (`measure_text`, `widevine`) |
| Canvas của cùng một profile, có cửa sổ so với headless | khác nhau (`5fb7…` so với `11d8…`) | **giống nhau** (`11d82ad8…`) |
| WebGL/WebGPU ở headless | không có | có, vẫn báo renderer đã giả |
| Màn hình headless, persona macOS | 1920×1080, DPR 1, `availHeight` = `height` | màn hình riêng theo persona (vd. 1470×956), DPR 2, `availTop` 37, `availHeight` 919 |
| `--disable-features=…` trên dòng lệnh trình duyệt (Playwright 1.53) | có | không |

- Cùng kết quả trên Playwright 1.53.0 và 1.62.0 (bản 1.62 vốn không truyền `--use-angle` rỗng nên không bị mất GPU, nhưng vẫn cần bộ đọc `--disable-features` mới).
- `--screen-info` đọc được `workAreaTop/Bottom/Left/Right` (đơn vị pixel vật lý, tức gấp đôi CSS khi DPR 2); khóa không tồn tại làm trình duyệt crash ngay khi khởi động, nên engine chỉ dùng các khóa này.
- Có cửa sổ: `--force-device-scale-factor` có hiệu lực (đã thử ép 1 trên màn Retina và DPR về 1), `--screen-info` bị bỏ qua, nên kích thước màn hình là của màn hình thật. Chưa thử màn ngoài 1080p thật.
- Chưa đo: Pixelscan, persona Windows/Linux sau thay đổi, host Windows/Linux, bất kỳ lượt nào qua proxy. Phần Windows (vùng làm việc trừ taskbar 40px) và phần `psutil` trên Windows/Linux được CI kiểm bằng test đơn vị, chưa có lượt chạy trình duyệt thật.

## Kết quả kiểm thử (2026-10-09, Windows 11, fingerprint-chromium 148.0.7778.215)

```bash
pytest chrome_engine/tests                 # 191 test; test cần browser tự skip nếu chưa fetch
pytest chrome_engine/tests -m "not browser"
python chrome_engine/e2e/detection_e2e.py headed headless   # cần internet
```

- Test đơn vị: release, fetch (checksum, rollback, path traversal), persona, proxy bridge (HTTP/SOCKS5 có auth, sai mật khẩu, upstream chết, 25 tunnel song song, body 3 MB), probe check (mỗi loại lệch đều bị bắt).
- Test tích hợp với browser thật: fingerprint nhất quán ở headed/headless/offscreen, brand Chrome/Edge, persona macOS trên Windows, emoji canvas không crash, cùng seed = cùng thiết bị, khác seed = khác thiết bị, cookie/localStorage/persona giữ qua lần mở sau, proxy HTTP và SOCKS5 có auth (không rò DNS), sai mật khẩu proxy không bao giờ đi thẳng, geoip, popup blocker hoạt động, storage partitioning bật, `Runtime.enable` không lộ, WebRTC theo proxy, 3 profile song song cách ly nhau.
- Runner: đúng thứ tự `CONTROL` → `BROWSER_STARTED`, điều khiển qua control server, lưu/khôi phục tab, runner bị kill cứng vẫn mở lại được profile, đóng tab cuối → `BROWSER_CLOSED`.
- Trang kiểm tra công khai, cả headed và headless: sannysoft pass toàn bộ, vượt Cloudflare challenge, BrowserScan "Normal", CreepJS 0% headless (Chrome thật chạy dưới Playwright: 33% headless).

## Kết quả kiểm thử (2026-10-09, macOS 15.3, Apple M1 Pro, fingerprint-chromium 148.0.7778.215)

- `fetch`: tải `.dmg`, kiểm SHA-256, giải nén bằng `hdiutil`; binary arm64 ký ad-hoc chạy được.
- Test tích hợp với browser thật: 23 pass, 1 skip (`test_macos_persona_on_windows_host`, chỉ chạy trên Windows).
- Probe persona macOS (headed và headless): 0 issue; WebGL báo GPU đã giả (vd. Apple M4), không lộ chip thật. *(Đo lại 2026-12-12 với Playwright 1.53: headless báo thêm `webgl_unavailable` vì GPU bị tắt; đã sửa, xem mục trên. Probe nay còn in cảnh báo cho các giới hạn của fork.)*
- Probe persona Windows: scrollbar 0px (scrollbar overlay của macOS khi cài đặt "Tự động"); font macOS lộ.
- Probe persona Linux: WebGL lộ `ANGLE Metal Renderer: Apple M1 Pro`, nên tổ hợp này bị từ chối.
- Trang kiểm tra công khai (headed và headless, persona macOS): sannysoft pass toàn bộ, vượt Cloudflare challenge, BrowserScan "Normal", CreepJS 0% headless. *(Rà soát 2026-12-11: fingerprint.com demo gọi là "bad bot", Pixelscan báo "Masking detected"; CreepJS có điểm "like headless" 31-44%. Kết quả mới ở mục trên.)*

## Giới hạn đã biết

Phần lớn nằm trong code C++ của bản fork hoặc là của máy chủ, không sửa được bằng cấu hình; `probe` (và `python -m chrome_engine probe`) báo chúng ở mức cảnh báo.

**Lỗi của bản fork (cần patch C++ hoặc nâng bản):**

- **`measureText()` của canvas trả độ rộng ≈ 0** (vd. −0,0003 thay vì ~95 px) mỗi khi bật `--fingerprint`, ở mọi seed. CreepJS hiện `textMetrics: -8.7e-8`, và trang vẽ chữ lên canvas (biểu đồ, editor, game) hiển thị sai. Không vá bằng JS vì trang đo được dấu vết của bản vá.
- **WebGPU lộ GPU thật**: `requestAdapter().info` báo vendor `apple`, architecture `metal-3` ở mọi persona, kể cả persona Windows. Tham số WebGL (`MAX_*`) và danh sách extension cũng là của GPU thật, giống nhau giữa mọi seed; chỉ chuỗi vendor/renderer và ảnh `readPixels` được giả.
- **Giọng đọc (`speechSynthesis`) là của máy chủ** (190 giọng macOS: Samantha, Aaron…), giống nhau giữa mọi profile và mọi persona.
- **Font là font của máy chủ**, fork chỉ ẩn/hiện một ít theo seed. Persona Windows trên Mac thiếu Segoe UI, Calibri, Consolas mà vẫn lộ Helvetica Neue, Lucida Grande; persona macOS thấy đủ font Mac (khác nhau chút theo seed).
- **WebRTC không có candidate mDNS** (`.local`) như Chrome thật. Không lộ IP, nhưng là một điểm khác nhỏ.
- **Tên timezone kiểu cũ**: JS báo `Asia/Saigon` kể cả khi truyền `Asia/Ho_Chi_Minh`; BrowserScan trừ 10% vì "khác timezone". Chưa đối chiếu Chrome thật.
- **`userAgentData.fullVersionList`** báo bản vá do fork chọn (vd. 148.0.7778.97), không phải số build thật.
- **Không có Widevine.** Bản build dựa trên ungoogled-chromium, CDM là mã độc quyền: video có DRM không phát được và trang kiểm tra được.
- **Bản 148 cũ hơn Chrome stable 11–12 bản chính** (stable lúc rà soát là 159/160), nhóm người dùng rất hiếm. Nâng bản gắn với lỗi crash emoji của 150, phải chạy lại `test_emoji_canvas_does_not_crash`.
- **fingerprint.com vẫn báo "Browser Tampering: Yes" và Pixelscan "Masking detected"** ở mọi lượt (nhiễu canvas/audio cộng với `measureText`).

**Phụ thuộc máy chủ và cách dùng:**

- **Trên máy Mac chỉ nên dùng persona macOS.** Persona Windows trên Mac bị fingerprint.com chấm "Virtual Machine", "Rare device" (Suspect Score 45–52, so với 15–20 của persona macOS), qua proxy Mỹ còn "VPN: OS mismatch", vì WebGPU, giọng đọc, font và tham số WebGL vẫn là của Mac; scrollbar là overlay 0px (đặt `defaults write org.chromium.Chromium AppleShowScrollBars Always` đưa về 15px, Windows thật là 17px, nhưng cài đặt đó áp dụng cho mọi Chromium cùng bundle id). Tương tự, nên chọn persona đúng hệ điều hành của máy chủ ở các máy khác.
- **Mỗi profile một proxy riêng.** Hai profile khác seed, cùng máy và cùng IP, được fingerprint.com demo gán **cùng một Visitor ID**: còn khoảng 12 giá trị lấy thẳng từ máy (tham số WebGL, WebGPU, giọng đọc, màn hình có cửa sổ, pin, audio hardware, thiết bị media, quota…) trùng nhau, đủ để nối hai profile khi chúng dùng chung IP. Có IP riêng thì đường liên kết yếu đi rõ rệt (bản demo dùng mô hình rút gọn, nên đây là dấu hiệu, chưa phải bằng chứng đầy đủ về hệ thống thật).
- **Màn hình.** Persona macOS mang màn hình Retina riêng (kích thước kiểu MacBook, thanh menu, DPR 2); headless khai đúng màn hình đó, nên các profile khác nhau. Khi **có cửa sổ**, fork bỏ qua `--screen-info`: kích thước và vùng làm việc là của màn hình thật (chỉ DPR được ép 2) nên các profile trên cùng máy chung số đó; `colorDepth`, P3/HDR cũng lấy từ màn hình thật, còn ở headless là 24/không P3. Persona Windows và Linux ở headless báo 1920×1080 (Windows trừ taskbar 40px) cho mọi profile.
- **Phát hiện qua thời gian phản hồi CDP chưa được xử lý.** Không có trang công khai nào bắt được, nhưng độ trễ chỉ đo được phía Playwright (~0,6–0,9 ms mỗi lệnh).
- **Chưa kiểm chứng Linux;** bản `.dmg` chỉ giải nén được trên macOS và chỉ chạy trên Apple Silicon.
- **Playwright ghim `>=1.53,<1.63`** (khớp giới hạn của camoufox). Engine đọc danh sách switch từ driver Playwright; nâng phiên bản phải chạy lại `pytest chrome_engine/tests` (test đọc driver không cần browser).
- **Nâng phiên bản fork** phải chạy lại toàn bộ test (đặc biệt `test_emoji_canvas_does_not_crash`) trước khi đổi `DEFAULT_VERSION`.

**Proxy bridge (loopback, không mật khẩu).** Chromium không gửi được mật khẩu cho proxy, nên bridge nghe trên `127.0.0.1` cổng ngẫu nhiên không xác thực. Trang web không dùng được nó (không gửi được `CONNECT`, request thường bị trả 400). Chương trình khác trên máy thì từng dùng ké được trong lúc profile đang mở; nay bridge chỉ phục vụ kết nối từ chính tiến trình chạy engine hoặc con cháu của nó (trình duyệt): với mỗi kết nối, `psutil` tra xem cổng nguồn của socket thuộc tiến trình nào; không thuộc cây tiến trình đó thì đóng ngay, không trả lời. Giới hạn: đây là giảm rủi ro, không phải ranh giới bảo mật. Tiến trình tự chạy trong cây của runner, hay tiến trình bơm mã vào trình duyệt, vẫn qua được; nếu lúc khởi động `psutil` không nhận ra kết nối của chính tiến trình (vd. bị hệ điều hành chặn) thì bỏ kiểm tra và engine ghi cảnh báo; có thể tắt hẳn bằng `ChromeEngine(restrict_bridge=False)`. Các cách khác đã cân nhắc và bỏ: mật khẩu cho bridge (Chromium chỉ gửi khi được hỏi qua CDP `Fetch`, tức chặn mọi request của trình duyệt, chậm đi, để lại dấu vết và không phủ worker); socket Unix hay named pipe (`--proxy-server` không hỗ trợ); địa chỉ loopback bí mật (không chạy trên macOS nếu chưa cấu hình alias, và chỉ là che giấu).
