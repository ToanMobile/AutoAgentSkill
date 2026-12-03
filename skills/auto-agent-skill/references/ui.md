# UI/UX — vùng `UI`

Bật khi kế hoạch hoặc diff chạm màn hình, component, style hay tài nguyên giao diện (mobile, web, Unity UI). Dùng ở kế hoạch (`risk_areas`), khi viết (trạm 3), ở proof của gate (bước 6) và ở review (các câu `UI-*`).

## 1. Trước khi viết dòng UI đầu tiên

- **Đọc hệ thiết kế của repo:** `DESIGN.md`, `PRODUCT.md`, `MOBILE-DESIGN.md`, file token, theme, và hai ba màn hình đã có gần nhất với việc đang làm. Chúng thắng mọi sở thích của bạn.
- Repo chưa có gì và task thêm màn hình mới: viết bảng màu, cỡ chữ, nhịp khoảng cách và đường cong chuyển động vào một file thiết kế **trước**, đưa file đó vào kế hoạch.
- **Chọn kiểu bề mặt**, vì nó quyết định mật độ và trọng tâm:

  | Kiểu | Ví dụ | Ưu tiên |
  |---|---|---|
  | Thuyết phục | Trang đích, màn chào, bảng giá | Một quan điểm rõ, tương phản chữ mạnh, một nút chính dứt khoát |
  | Vận hành | Bảng điều khiển, danh sách, cài đặt, form | Quét mắt nhanh, mẫu quen của nền tảng, rõ ràng hơn trang trí |
  | Đọc | Tài liệu, bài viết, log | Độ dài dòng dễ chịu, nhịp chữ, lướt được |
  | Trải nghiệm | Thư viện ảnh, trình phát | Nội dung dẫn đầu, khung giao diện lùi lại |

- **Tinh chỉnh hay làm lại.** Mặc định là tinh chỉnh: giữ nhận diện đang có, sửa khoảng cách, căn hàng, chữ, trạng thái biên. Chỉ làm lại khi yêu cầu nói vậy; khi đó thay token một cách sạch và theo một hướng duy nhất, không lai hai hướng.
- Đoán ý định sản phẩm từ repo. Không dừng lại hỏi màu hay font. Không gọi API tạo ảnh trả tiền.
- **Làm theo bốn lượt, đúng thứ tự:** (1) *định hình* — xét luồng người dùng, thứ bậc thị giác và mật độ thông tin trước khi code; (2) *lọc* — bỏ đường kẻ và khung thừa, làm dịu widget ồn, thay nhãn mơ hồ; (3) *gia cố* — thử chuỗi dịch dài, số dài, khung hẹp, chế độ tối, chỉ dùng bàn phím; (4) *đánh bóng* — siết căn hàng, nhịp khoảng cách và chữ cuối cùng.

## 2. Bốn trạng thái của mỗi màn hình

Màn hình có dữ liệu phải có đủ bốn trạng thái. Thiếu một trạng thái là thiếu việc.

| Trạng thái | Phải có |
|---|---|
| Đang tải | Khung xương khớp bố cục thật, không chỉ một vòng xoay trơ trọi |
| Rỗng | Giải thích theo đúng ngữ cảnh, và **một** hành động chính kế tiếp |
| Lỗi | Nguyên nhân hiểu được, và nút Thử lại hoạt động thật |
| Có dữ liệu | Định dạng theo dữ liệu thật, cắt chữ và xuống dòng đúng, không nhãn nào bị cắt |

## 3. Chuẩn đo được

**Tiếp cận — bắt buộc**

- Tương phản chữ từ 4,5:1; chữ lớn từ 3:1.
- Mọi điều khiển có nhãn ngữ nghĩa; ảnh có mô tả thay thế.
- Thứ tự focus hợp lý, viền focus nhìn thấy được, dùng được chỉ bằng bàn phím.
- Chịu được chữ phóng 200% mà không vỡ, không cắt.
- Không truyền nghĩa chỉ bằng màu (trạng thái, biểu đồ).
- Tôn trọng thiết lập giảm chuyển động của hệ điều hành.

**Thao tác — bắt buộc**

- Vùng chạm tối thiểu 48dp (Android), 44pt (iOS), 44px (web); cách nhau ít nhất 8px.
- Hành động đắt (gửi, trả tiền, ký, duyệt): vô hiệu ngay ở lần chạm đầu, hiện đang xử lý, chống chạm lặp ít nhất 1000 ms.
- Nút chính nằm trong tầm ngón cái ở mobile.
- Bàn phím mềm không che ô đang nhập hay nút gửi. Nội dung không chui dưới tai thỏ, thanh hệ thống, vùng an toàn.
- Quay lại đi đúng nơi người dùng chờ đợi; thanh điều hướng dưới không quá 5 mục.

**Bố cục và chuyển động**

- Giữ chỗ trước cho ảnh và nội dung tải sau, để bố cục không nhảy (CLS dưới 0,1 trên web).
- Chỉ animate `transform` và `opacity`.
- Không cuộn ngang ngoài ý muốn; không phần tử nào tràn khung chứa.
- Mỗi màn hình có **một** điểm neo thị giác và một việc chính.

**Form và dữ liệu**

- Nhãn luôn hiện, không dùng placeholder thay nhãn.
- Báo lỗi tại chỗ, giữ nguyên những gì người dùng đã nhập.

**Token và chống giao diện "máy làm"**

- Dùng token ngữ nghĩa (`surface`, `onSurface`, `primary`, `danger`…), không màu trần trong component. Nhịp khoảng cách 4/8/12/16/24/32.
- Không: xám trơ `#808080`, gradient tím–xanh sáo mòn, thẻ lồng trong thẻ, ô icon trên mọi tiêu đề, emoji làm biểu tượng giao diện, viền thẻ lặp lại ở nơi chữ và khoảng trắng làm được việc.

**Chữ trên giao diện**

- Nhãn ngắn, bắt đầu bằng động từ, nói đúng việc sẽ xảy ra. Không chữ đệm ("Chào mừng trở lại").
- Không chữ giữ chỗ, không `localhost`, không lorem ipsum.

**Chịu được ca biên**

- Chuỗi dài hơn 40% (bản dịch), số rất dài, tên rất dài.
- Khung hẹp nhất mà sản phẩm hỗ trợ; chế độ tối nếu app có; phải-sang-trái nếu app có.

## 4. Theo nền tảng

- **Mobile native** (Compose, SwiftUI, Flutter, React Native): xử lý tràn viền bằng inset của hệ thống (`WindowInsets`, `safeAreaInsets`, `SafeArea`); tránh bàn phím; theo mẫu điều hướng của nền tảng.
- **Web:** HTML ngữ nghĩa và landmark; TypeScript nghiêm, không `any` để thoát kiểu; làm sạch HTML và URL không tin cậy; ảnh đầu trang có kích thước định trước để giữ LCP; console và network không có lỗi.
- **Unity UI:** dùng sprite atlas và 9-slice thay cho panel bị kéo giãn; phản hồi khi nhấn (co 0,95); tắt `raycastTarget` ở phần tử trang trí; theo `Screen.safeArea`; mỗi asset thêm, chuyển hay đổi tên đi kèm file `.meta`; đồ thị `.asmdef` không vòng.

## 5. Chụp và đo sau khi render

Đây là phần proof của gate (`gate.md`, bước 6) cho task có vùng `UI`. Đo trên **màn hình đã render thật**, không suy từ code.

**Bộ ảnh tối thiểu.** Với mỗi màn hình diff chạm:

- trạng thái có dữ liệu;
- mỗi trạng thái đang tải, rỗng, lỗi mà diff thêm hoặc sửa;
- trên khung hẹp nhất được hỗ trợ. Web: thêm 1440×900 và 390×844;
- chế độ tối nếu app có; bàn phím đang mở nếu màn hình có ô nhập; chữ 200% nếu diff đổi bố cục chữ.

Trạng thái nào không dựng được trong môi trường này thì ghi vào mục "Còn hở" kèm lý do. Không có ảnh nào thì là `BLOCKED: proof required`.

**Đo gì.** Dùng công cụ repo đã có (Playwright, Cypress, Maestro, XCUITest, test của Compose, `uiautomator dump`…). Không thêm dependency chỉ để đo.

| Hạng mục | Cách đo | Đạt khi |
|---|---|---|
| Tràn ngang | `scrollWidth` so với `clientWidth`, hoặc biên của cây giao diện | Không tràn |
| Cắt, che | Biên của nhãn và nút so với cạnh màn hình, tai thỏ, bàn phím, thanh dính | Không phần tử tương tác nào bị cắt hay bị che |
| Vùng chạm | Kích thước hộp thật của phần tử tương tác | Đạt ngưỡng ở mục 3 |
| Tương phản | Màu chữ và màu nền **đã tính ra** | Đạt ngưỡng ở mục 3 |
| Token | Màu, font, khoảng cách đã tính so với hệ thiết kế | Không lệch token |
| Lỗi runtime | Console và network (web), logcat hay log thiết bị (mobile) | Không lỗi mới |

Ghi kết quả thành bảng trong báo cáo, nhãn `[tự chạy]`: thiết bị hoặc khung nhìn, phần tử trượt, giá trị đo được, sha256 của ảnh.

**Giữ bằng chứng trung thực.** Không cắt ảnh để giấu lỗi. Không dùng ảnh trắng, ảnh cũ, ảnh của commit khác. Không hạ ngưỡng lint hay tắt assertion bố cục để qua.

Ảnh lưu ở thư mục bằng chứng của task. Khi gọi reviewer, chép ảnh vào `.aas/proof/` trong checkout của từng agent (`reviewers.md`).

## 6. Câu hỏi cho reviewer

Hỏi khi `risk_areas` có `UI`. Đây là **mục chặn**, mức P1. Bằng chứng là `file:dòng` trong diff; riêng `UI-VISUAL` dẫn `ảnh:<tên file>` kèm mô tả vùng lỗi.

| ID | Câu hỏi |
|---|---|
| `UI-STATES` | Màn hình có dữ liệu trong diff có thiếu trạng thái đang tải, rỗng hoặc lỗi không; trạng thái lỗi có thiếu đường thử lại không? |
| `UI-A11Y` | Diff có thêm phần tử tương tác thiếu nhãn ngữ nghĩa, màu chữ không đạt tương phản, nghĩa chỉ truyền bằng màu, hoặc làm hỏng thứ tự focus không? |
| `UI-ERGO` | Diff có vùng chạm dưới ngưỡng, hành động đắt thiếu chống chạm lặp, nội dung chui dưới vùng an toàn hoặc bị bàn phím che không? |
| `UI-TOKENS` | Diff có dùng màu, font, khoảng cách trần thay cho token của hệ thiết kế, hoặc rơi vào các mẫu bị cấm ở mục 3 không? |
| `UI-LAYOUT` | Diff có gây nhảy bố cục, tràn ngang, cắt chữ với chuỗi dài hoặc khung hẹp, hoặc animate thuộc tính ngoài `transform` và `opacity` không? |
| `UI-COPY` | Diff có để lại chữ giữ chỗ, nhãn mơ hồ, hoặc thông báo lỗi không nói được người dùng phải làm gì không? |
| `UI-VISUAL` | Mở từng ảnh proof: có chỗ nào tràn, cắt, chồng lấp, lệch hàng, khó đọc, hoặc trạng thái trong ảnh không khớp với thay đổi của diff không? |
| `UI-PROOF` | Bộ ảnh có thiếu một trạng thái hoặc khung nhìn bắt buộc ở mục 5 mà báo cáo không nêu lý do không? |

Reviewer nào không mở được ảnh thì ghi rõ điều đó trong `evidence` của `UI-VISUAL` và trả `no`; khi **cả hai** reviewer đều không mở được ảnh, báo cáo ghi `UI-VISUAL: chưa ai xem ảnh` vào mục "Còn hở".
