# App mobile — tuân thủ store

Dùng khi repo có dự án Android hoặc iOS và diff chạm `AndroidManifest.xml`, mức SDK trong Gradle, `Info.plist`, `project.pbxproj`, `PrivacyInfo.xcprivacy`, `app.json` của Expo, quyền, đăng nhập, mua hàng hoặc code tài khoản. Repo không có app mobile thì bỏ qua và ghi `store: không áp dụng`.

Có hai tầng. Gate (bước 5) bắt những gì đọc tĩnh được chắc chắn. Phần còn lại bạn tự xét bằng cách đọc code và ghi bằng chứng. Gate `CLEAR` là cần, chưa phải đủ.

Upload và submit lên store luôn là việc của người (`SKILL.md`, Luật cứng).

## 1. Làm việc với phát hiện của gate

- Sửa **nguyên nhân ở file nguồn**. Không sửa file sinh ra, không tắt bước quét, không hạ mức `targetSdk` tối thiểu để qua.
- Gate lại sau mỗi lần sửa; báo cáo ghi trạng thái trước và sau.
- Phát hiện bạn cho là sai: ghi vào báo cáo kèm file và dòng. Không lặng lẽ bỏ qua.
- **Mục `unresolved`** là giá trị không đọc tĩnh được (biến Gradle, `$(VAR)` trong plist, `app.config.js`). Tự tìm giá trị thật trong output build hoặc manifest đã gộp, rồi xét theo đúng luật đó. Chưa giải được thì nó vẫn bị trừ điểm cơ học.

## 2. Luật Critical — chặn

| Mã | Bắt gì | Sửa thế nào |
|---|---|---|
| `AND-001` | `android:debuggable="true"` trong manifest chính hoặc phát hành | Xoá thuộc tính; build type tự đặt. Công cụ chỉ dùng khi debug thì chuyển sang `src/debug/AndroidManifest.xml` |
| `AND-002` | Component có `<intent-filter>` mà thiếu `android:exported` | Thêm cho mọi activity, service, receiver, provider có filter: `true` chỉ khi app khác phải khởi động được nó (launcher, deep link, chia sẻ), còn lại `false`. Component `exported` phải kiểm mọi thứ trong intent tới |
| `AND-003` | `targetSdk` thấp hơn mức store yêu cầu (hiện là 36 cho app và bản cập nhật mới; Wear OS và Automotive 35, TV và XR 34) | Nâng ở nơi nó được định nghĩa, rồi **đi qua thay đổi hành vi của từng mức API đã vượt** và thử trên thiết bị ở mức mới. Chỉ nâng con số mà không thử là đổi một lần bị chặn lấy một loạt crash |
| `IOS-001` | `NS…UsageDescription` rỗng hoặc là chữ giữ chỗ | Viết mục đích theo ngôn ngữ của chính app: truy cập gì, để làm gì. Sai: `TODO`, `Camera`. Đúng: "Quét mã vạch trên kiện hàng để thêm vào danh sách gửi". Sửa ở mọi bản dịch. App không dùng tài nguyên đó thì gỡ cả khoá lẫn code hay SDK xin nó |
| `IOS-002` | Dùng API thuộc nhóm phải khai lý do mà không có `PrivacyInfo.xcprivacy` | Thêm manifest vào target của app, khai từng nhóm dưới `NSPrivacyAccessedAPITypes` với mã lý do khớp cách dùng thật. Lấy mã từ danh sách hiện hành của Apple; không bịa, không lấy mã đầu tiên biên dịch được |

Nhóm API của `IOS-002`:

| API thấy trong code | Nhóm |
|---|---|
| `UserDefaults`, `NSUserDefaults` | `NSPrivacyAccessedAPICategoryUserDefaults` |
| `fileModificationDate`, `contentModificationDateKey`, `creationDateKey` | `NSPrivacyAccessedAPICategoryFileTimestamp` |
| `systemUptime`, `mach_absolute_time` | `NSPrivacyAccessedAPICategorySystemBootTime` |
| `volumeAvailableCapacity…`, `systemFreeSize` | `NSPrivacyAccessedAPICategoryDiskSpace` |
| `activeInputModes` | `NSPrivacyAccessedAPICategoryActiveKeyboards` |

Kotlin Multiplatform cũng tính: code dưới `src/iosMain/` (và `appleMain`, `iosArm64Main`…) gọi cùng các API đó qua `platform.*`.

## 3. Luật Warn — không chặn, nhưng mỗi cái cần một quyết định ghi lại

| Mã | Bắt gì | Xử lý |
|---|---|---|
| `AND-101` | `usesCleartextTraffic="true"` mà không có `networkSecurityConfig` | Dùng HTTPS. Một host thật sự cần HTTP thì chỉ cho phép host đó trong network security config |
| `AND-102` | Quyền nhạy cảm: `READ_SMS`, `READ_CALL_LOG`, `MANAGE_EXTERNAL_STORAGE`, `REQUEST_INSTALL_PACKAGES`, `QUERY_ALL_PACKAGES`, `ACCESS_BACKGROUND_LOCATION` | Ưu tiên lựa chọn hẹp hơn (SMS Retriever, trình chọn ảnh, `<queries>`, vị trí foreground). Giữ lại thì người dùng phải khai trong Play Console: ghi `needs_human:`. Xem cả manifest đã gộp, vì thư viện có thể tự thêm quyền |
| `AND-103` | `allowBackup="true"` | Đặt `false`, hoặc giữ và loại bí mật bằng luật backup |
| `IOS-101` | Có privacy manifest nhưng thiếu nhóm cho một API đang dùng | Thêm nhóm với lý do thật |
| `IOS-102` | Chuỗi mô tả mục đích ngắn hơn 10 ký tự | Viết lại như `IOS-001` |

## 4. Bốn mục phải tự xét

Gate không quyết được các mục này. Với mỗi mục: tìm, đọc đường code, rồi ghi `áp dụng / không áp dụng`, bằng chứng (file và dòng, hoặc màn hình đã tới được), và kết luận. "Không tìm thấy" phải kèm lệnh tìm đã chạy. Chính sách store thay đổi: khi kết luận dựa vào một ngoại lệ hay chương trình theo vùng, dẫn nguyên văn chính sách hiện hành cho người dùng thay vì tin trí nhớ.

**Xoá tài khoản.** Áp dụng khi app có đăng ký hoặc lần đăng nhập đầu tạo tài khoản.

- Cần thấy: một mục trong cài đặt tới được (không phải URL ẩn); lời gọi client và endpoint server **xoá thật**, không chỉ vô hiệu; thu hồi token bên thứ ba (token Sign in with Apple phải thu hồi khi xoá); giữ lại gì và vì sao.
- Trượt khi: đường duy nhất là "email hỗ trợ"; nút chỉ đăng xuất hay vô hiệu; tài khoản tạo trong app mà chỉ xoá được trên web.

**Sign in with Apple (iOS).** Áp dụng khi app iOS có đăng nhập Google, Facebook hay bên thứ ba tương tự cho tài khoản chính.

- Cần thấy: danh sách nhà cung cấp ở màn đăng nhập và trong cấu hình SDK; entitlement và nút Sign in with Apple cùng màn hình, nổi bật ngang các nút kia; xử lý email relay riêng tư và tên chỉ được trả ở lần đăng nhập đầu.
- Không áp dụng khi app chỉ dùng hệ tài khoản riêng, hoặc thuộc một ngoại lệ của hướng dẫn hiện hành; xác nhận ngoại lệ theo văn bản hiện hành.

**Thanh toán.** Áp dụng khi app mở khoá thứ gì đó sau khi trả tiền, hoặc hiện giá hay gói.

- Hàng số, gói thuê bao và tính năng dùng trong app bán qua hệ thanh toán của store. Hàng vật lý và dịch vụ dùng ngoài app thì dùng cách khác.
- Cần thấy: mọi điểm vào mua hàng và SDK nào hoàn tất nó; mọi trang thanh toán web, SDK cổng thanh toán, link hay chữ đưa người dùng đi nơi khác để trả cho hàng số; nút khôi phục giao dịch; điều khoản và giá hiện trước khi mua.
- Link mua ngoài và thanh toán thay thế chỉ tồn tại trong các chương trình theo vùng. Không tự cho là mình thuộc diện đó: báo các quốc gia phát hành và điều tìm thấy, ghi `needs_human:`.

**Nội dung giữ chỗ và chưa hoàn thiện.**

- Tìm: `lorem ipsum`, `TODO`, `Coming soon`, dữ liệu mẫu trong màn hình và chuỗi phát hành; icon, splash, tên app mặc định của template; nút chết, màn hình trống; link 404; menu debug, tài khoản test, endpoint staging tới được trong bản phát hành.
- App cần đăng nhập thì bản nộp cần một tài khoản demo cho người duyệt. Báo có hay chưa; không bao giờ commit mật khẩu của nó.

## 5. Trong báo cáo

Kết thúc mục "Nguy cơ bug mới" bằng một bảng ngắn: trạng thái store trước và sau; từng mã luật đã sửa (file, dòng); từng Warn và quyết định; từng giá trị `unresolved` và cách đã giải; bốn mục tự xét với kết luận và bằng chứng.

Việc cần người thì liệt kê riêng ở mục "Cần người": khai báo trong console, tài khoản demo, quyết định thanh toán theo vùng.
