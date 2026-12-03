# Chuẩn production — vùng rủi ro

Một thay đổi đi vào sản phẩm có rất nhiều người dùng phải đúng cả khi chạy thật: dữ liệu lớn, nhiều phiên bản client cùng sống, triển khai cuốn chiếu, phụ thuộc hỏng giữa chừng. Test xanh trên máy bạn chưa nói gì về những điều đó.

File này chia các rủi ro ấy thành **vùng**. Vùng nào diff chạm thì luật của vùng đó bật; vùng không chạm thì bỏ qua. Repo đặt `prod: always` thì mọi vùng (trừ `UI` và `MONEY` khi không liên quan) bật cho mọi task có code.

Dùng ở ba chỗ: kế hoạch khai `risk_areas` (trạm 1), bạn làm theo luật khi viết (trạm 3), reviewer hỏi các câu `PROD-*` (trạm 5).

## 1. Vùng nào bật

| Vùng | Bật khi kế hoạch hoặc diff chạm |
|---|---|
| `DATA` | Migration, DDL, model ORM, schema; định dạng lưu xuống đĩa hay gửi qua hàng đợi (JSON, TOML, protobuf, SQLite); script backfill |
| `API` | Route, handler, RPC công khai; file OpenAPI, GraphQL, proto; chữ ký hàm của SDK hay thư viện xuất ra ngoài; schema của event, webhook, deep link |
| `PERF` | Code nằm trên đường xử lý request, vòng lặp theo dữ liệu người dùng, đường render hay khung hình; truy vấn DB mới hoặc đổi; cache; nạp danh sách |
| `RELY` | Lời gọi ra ngoài (HTTP, RPC, DB, hàng đợi, file, tiến trình con); retry, timeout, khoá, luồng, tác vụ nền, consumer |
| `OBS` | Endpoint, job, worker hoặc đường lỗi mới; đổi log, metric, trace, cảnh báo |
| `SEC` | Xác thực, phân quyền, phiên; phân tích input từ ngoài; đường dẫn file; tiến trình con; mã hoá; bí mật; webview, intent, deep link; upload |
| `PRIV` | Trường dữ liệu cá nhân; log, analytics, crash report có dữ liệu người dùng; SDK bên thứ ba; xuất hay xoá dữ liệu |
| `MONEY` | Thanh toán, hoá đơn, số dư, hạn mức, điểm thưởng, kiểm biên lai mua hàng |
| `ROLLOUT` | Thay đổi hành vi người dùng thấy được trên sản phẩm đang chạy; hợp đồng giữa client đã phát hành và server; cờ tính năng; cấu hình từ xa |
| `DEP` | Thêm hoặc nâng dependency trong manifest hay lockfile |
| `UI` | Màn hình, component, style, tài nguyên giao diện. Luật nằm ở `ui.md` |

Phân vân một vùng có bật hay không thì là có. Người phản biện soát việc khai vùng ở `PLAN-PROD`; gate tính lại từ diff thật; reviewer bắt vùng bị bỏ sót bằng `PROD-UNDECLARED`.

## 2. Luật của từng vùng

Mỗi vùng có hai phần: **phải làm**, và **bằng chứng** đưa vào báo cáo với nhãn `[tự chạy]`.

### DATA — dữ liệu và schema

- **Mở rộng → chuyển → thu gọn.** Một thay đổi schema đi qua ba bước triển khai riêng: thêm cái mới (tương thích ngược), chuyển code và dữ liệu sang, rồi mới gỡ cái cũ. Mỗi bước tự triển khai được và tự lùi được. Bước gỡ (xoá cột, xoá bảng, đổi kiểu làm mất dữ liệu) là **một task riêng**, không bao giờ đi cùng bản đổi code.
- **Code cũ và code mới cùng chạy trên một schema** ở mọi thời điểm: triển khai cuốn chiếu và các phiên bản app cũ luôn có lúc chạy song song với bản mới.
- **Không giữ khoá lâu trên bảng lớn.** Thêm cột cho phép null hoặc có default không ghi lại cả bảng; tạo index theo cách không chặn ghi; backfill theo lô, có giới hạn tốc độ, chạy lại được từ chỗ dừng. Không gói một lần ghi lại cả bảng vào một transaction.
- **Migration có đường về** và có test: chạy lên, chạy xuống, chạy lên lần nữa, trên dữ liệu có các hàng biên (null, rỗng, trùng, cực dài).
- **Định dạng lưu trữ có phiên bản.** Trình đọc mới đọc được dữ liệu cũ; dữ liệu do code mới ghi thì code cũ không vỡ khi gặp.
- Bằng chứng: lệnh và kết quả của test migration; câu trả lời cho "lùi code về bản trước thì dữ liệu mới ghi còn đọc được không".

### API — hợp đồng với bên gọi

- **Chỉ thêm, không phá.** Thêm trường tuỳ chọn, thêm endpoint. Không xoá, không đổi tên, không đổi kiểu, không đổi nghĩa một trường đang có. Bên nhận bỏ qua trường lạ. Thêm giá trị enum thì client cũ phải xử lý được giá trị không biết.
- Thay đổi phá hợp đồng cần phiên bản mới của endpoint và đường ngừng dùng bản cũ; đó là một quyết định lớn.
- **Client đã phát hành sống rất lâu.** Server phải phục vụ được các bản app cũ còn đang dùng. Không dựa vào việc "mọi người sẽ cập nhật".
- Danh sách trả về **có phân trang và có trần**. Payload vào có giới hạn kích thước. Endpoint ghi có khoá idempotency. Endpoint công khai mới có giới hạn tần suất.
- Bằng chứng: test hợp đồng cho thấy request và response kiểu cũ vẫn chạy.

### PERF — hiệu năng trên đường nóng

- Nêu độ phức tạp theo kích thước dữ liệu thật. Không `O(N²)` ở chỗ map hay set giải được. Không truy vấn trong vòng lặp (N+1): gộp lô hoặc join.
- Mỗi truy vấn mới có index phục vụ; dẫn tên index hoặc kế hoạch thực thi.
- Không nạp cả tập dữ liệu vào bộ nhớ: stream hoặc phân trang. Không I/O chặn trên luồng chính hay luồng UI.
- Cache phải có hạn sống, có cách làm mới khi dữ liệu đổi, và không để nhiều request cùng tính lại một khoá khi nó hết hạn.
- Client: không render lại vô hạn; danh sách dài thì ảo hoá; ảnh có kích thước định trước; theo dõi kích thước bundle. Unity: không cấp phát trên heap trong `Update`/`FixedUpdate`/`LateUpdate` (dùng API `NonAlloc` với bộ đệm sẵn, cache `WaitForSeconds`, `StringBuilder` cho HUD, vòng `for` có chỉ số, không LINQ hay lambda bắt biến; cache `Camera.main` và `GetComponent`; pool đối tượng sinh nhiều).
- Bằng chứng: **đo trước và sau** bằng benchmark sẵn có của repo; không có thì một test đếm số truy vấn, số lần cấp phát hoặc thời gian trên dữ liệu cỡ lớn. Ghi con số vào báo cáo. Chậm hơn quá 10% trên đường nóng mà spec không chấp nhận là một phát hiện P1.

### RELY — độ tin cậy

- Mỗi lời gọi ra ngoài có **timeout kết nối và timeout đọc**. Retry có trần, có lùi kèm ngẫu nhiên, và **chỉ cho thao tác idempotent**.
- Phụ thuộc hỏng thì hệ thống xuống cấp có chủ đích (trả lỗi rõ, dùng giá trị dự phòng, ngắt mạch), không treo và không kéo sập phần còn lại.
- Consumer xử lý lại một message không gây hậu quả gấp đôi; message hỏng có chỗ để riêng; hàng đợi và pool có giới hạn.
- Đóng stream, file, handle, kết nối trên **mọi** đường, kể cả đường lỗi. Huỷ timer, listener, token khi vòng đời kết thúc.
- Tương tranh: nêu rõ ai giữ khoá nào, thứ tự khoá, điều gì xảy ra khi hai request cùng sửa một bản ghi.
- Không nuốt lỗi; không `unwrap()`/`expect()`/`!!` trên đường production.
- Bằng chứng: ít nhất một test tiêm lỗi (phụ thuộc trả lỗi hoặc quá giờ) cho thấy hành vi xuống cấp đúng như mô tả.

### OBS — quan sát được khi chạy thật

- Đường mới có log **có cấu trúc** kèm mã tương quan; không có bí mật, token, email hay dữ liệu cá nhân trong log.
- Có số đo cho ba câu hỏi: gọi bao nhiêu, lỗi bao nhiêu, mất bao lâu. Lỗi có mã phân biệt được và nói được bước xử lý.
- Thân PR có một đoạn **vận hành**: nhìn vào đâu để biết thay đổi này đang hỏng, và lùi lại bằng cách nào.
- Bằng chứng: tên log, metric đã thêm; test hoặc output cho thấy trường nhạy cảm đã được che.

### SEC — bảo mật và ranh giới tin cậy

- Mọi endpoint mới kiểm **xác thực và phân quyền ở server**, tới từng đối tượng: người dùng chỉ đọc và sửa được tài nguyên của mình.
- Input từ ngoài được kiểm ở ranh giới và **đóng khi nghi ngờ**. Truy vấn có tham số. Output được mã hoá theo ngữ cảnh. Chống CSRF. URL do người dùng đưa vào không được dùng để gọi vào mạng nội bộ. HTML và URL không tin cậy phải được làm sạch.
- Đường dẫn file: chuẩn hoá, chặn `..` và symlink, không đọc đường dẫn tuỳ ý trên máy chủ. Tiến trình con chạy bằng mảng tham số, không ghép chuỗi shell.
- Bí mật lấy từ kho bí mật hoặc biến môi trường, không nằm trong code; file khoá và DB riêng tư chỉ chủ đọc được.
- Mobile: kiểm intent, deep link và dữ liệu vào webview như input không tin cậy.
- Kế hoạch có **ghi chú mối nguy** không quá 5 dòng: tài sản nào, cửa vào nào, kiểu lạm dụng nào, chặn bằng gì.
- Bằng chứng: test cho ca bị từ chối (không đăng nhập, sai chủ, input độc hại).

### PRIV — dữ liệu cá nhân

- Thu ít nhất có thể. Không đưa dữ liệu cá nhân vào log, analytics, crash report.
- Dữ liệu mới thuộc về người dùng thì **đường xoá tài khoản và đường xuất dữ liệu phải phủ tới nó**.
- Mã hoá khi truyền và khi lưu. SDK bên thứ ba mới: nêu nó nhận dữ liệu gì.
- Loại dữ liệu cá nhân **mới** (vị trí, danh bạ, sinh trắc, sức khoẻ, tài chính, trẻ em) cần người xét về pháp lý: ghi `needs_human: xét pháp lý cho việc thu <loại dữ liệu>`.
- Bằng chứng: danh sách trường dữ liệu cá nhân mà diff thêm hoặc chạm, và nơi chúng đi tới.

### MONEY — tiền và hạn mức

- Mọi thao tác ghi tiền **idempotent**: gọi lại không trừ hai lần. Dùng kiểu số thập phân hoặc số nguyên đơn vị nhỏ nhất, không dùng số thực.
- Có dấu vết kiểm toán cho mỗi thay đổi số dư. Kiểm biên lai và giá **ở server**.
- Nút tiêu tiền, gửi, ký, duyệt: vô hiệu ngay ở lần chạm đầu, hiện trạng thái đang xử lý, chống chạm lặp ít nhất 1000 ms.
- Bằng chứng: test gọi lặp, test hai request đồng thời, test làm tròn.

### ROLLOUT — đưa ra cho người dùng

- Thay đổi hành vi có rủi ro đi sau **cờ tính năng, mặc định tắt**, nếu repo có cơ chế cờ. Không có cơ chế cờ thì thân PR ghi rõ các bước lùi lại.
- Thay đổi không phụ thuộc thứ tự triển khai: chạy được khi server cũ và mới cùng sống, khi client cũ gặp server mới và ngược lại.
- Không gộp migration, đổi code và bật cờ thành một bước không lùi được.
- Bản mobile đã phát hành không thu hồi được: phần rủi ro phải tắt được từ server, và server phải chịu được bản app cũ.
- Bằng chứng: tên cờ và giá trị mặc định; hoặc các bước lùi lại đã ghi trong thân PR.

### DEP — phụ thuộc

- Trước khi thêm: thư viện chuẩn hay code sẵn có trong repo làm được không.
- Dependency mới phải: còn được bảo trì, giấy phép hợp với repo, ghim phiên bản và có trong lockfile, không có lỗ hổng nghiêm trọng đã biết.
- Chạy công cụ kiểm của stack nếu máy có (`cargo audit`, `npm audit`, `pip-audit`, `osv-scanner`…) và ghi exit code. Không có công cụ thì ghi `chưa quét — <lý do>` vào mục "Còn hở".
- Client: nêu mức tăng kích thước gói.
- Manifest là file khoá mức cứng, nên thay đổi này cần đồng thuận `PASS` của hai reviewer độc lập (`gate.md`, bước 4).

## 3. Câu hỏi cho reviewer

Hỏi các câu của những vùng có trong `risk_areas`. Đây là **mục chặn**: `yes` là trượt, và phải dẫn `file:dòng` trong diff (hoặc `<file>:1` cho một thiếu sót).

| ID | Câu hỏi | Mức |
|---|---|---|
| `PROD-DATA` | Diff có bước schema hay dữ liệu nào không lùi được, làm vỡ code đang chạy, giữ khoá lâu trên bảng lớn, hoặc gộp bước gỡ với bước đổi code không? | P0 nếu có thể mất dữ liệu, còn lại P1 |
| `PROD-API` | Diff có phá hợp đồng với client hay bên gọi đang tồn tại không; có danh sách không trần, endpoint ghi thiếu idempotency không? | P1 |
| `PROD-PERF` | Diff có thêm N+1, `O(N²)` theo dữ liệu người dùng, truy vấn thiếu index, nạp không giới hạn, I/O chặn luồng chính, hoặc thiếu số đo trước–sau trên đường nóng không? | P1 |
| `PROD-RELY` | Diff có lời gọi ra ngoài thiếu timeout, retry trên thao tác không idempotent, tài nguyên không đóng trên đường lỗi, hoặc lỗi bị nuốt không? | P1 |
| `PROD-OBS` | Đường mới có thiếu log, số đo hoặc mã lỗi để biết nó hỏng khi chạy thật không; log có lộ bí mật hay dữ liệu cá nhân không? | P1; lộ bí mật là P0 |
| `PROD-SEC` | Diff có thiếu kiểm xác thực hay phân quyền tới từng đối tượng, tin input từ ngoài, ghép chuỗi vào truy vấn hay shell, hoặc mở đường đọc file tuỳ ý không? | P0 |
| `PROD-PRIV` | Diff có thu, ghi log hoặc gửi đi dữ liệu cá nhân mà không cần, hoặc bỏ sót đường xoá và xuất dữ liệu không? | P1 |
| `PROD-MONEY` | Diff có thao tác tiền không idempotent, dùng số thực cho tiền, tin giá hay biên lai từ client, hoặc thiếu dấu vết kiểm toán không? | P0 |
| `PROD-ROLLOUT` | Thay đổi có đòi mọi client hoặc mọi server cùng cập nhật một lúc, hoặc thiếu cả cờ tắt lẫn bước lùi lại không? | P1 |
| `PROD-DEP` | Dependency mới có thiếu ghim phiên bản, giấy phép không hợp, không còn bảo trì, hoặc có lỗ hổng nghiêm trọng đã biết không? | P1 |
| `PROD-UNDECLARED` | Diff có chạm một vùng ở mục 1 mà `risk_areas` không khai không? | P1 |

## 4. Vùng không tự merge

Dù repo đặt `land: merge`, task chạm một trong các điều sau **dừng ở PR** như `land: pr`. Đây không phải việc cần người làm thay; dòng thứ ba của báo cáo ghi `Sẵn sàng merge — vùng <tên>: người bấm merge`.

- `DATA` có migration chạy trên dữ liệu thật;
- `MONEY`;
- `SEC` có đổi xác thực hoặc phân quyền;
- `PRIV` có loại dữ liệu cá nhân mới;
- `API` có thay đổi phá hợp đồng.

## 5. Việc nằm ngoài một task

Một task không tự chứng minh được mọi thứ một sản phẩm lớn cần. Những việc dưới đây là của người và của hệ thống vận hành. Bạn không giả vờ đã làm; khi thay đổi cần tới chúng, ghi **đúng việc cần làm** vào mục "Còn hở / chưa kiểm" của báo cáo:

- thử tải trên môi trường giống production; ước lượng dung lượng;
- đặt ngưỡng cảnh báo và mục tiêu mức dịch vụ;
- phát hành theo từng phần người dùng và theo dõi số đo trong lúc đó;
- kiểm thử xâm nhập; xét pháp lý và quyền riêng tư;
- xử lý sự cố và trực vận hành.

AC nào **đòi** một trong các việc này thì AC đó là `needs_human:`.
