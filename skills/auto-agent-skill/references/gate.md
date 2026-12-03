# Trạm 4 — Gate

Chạy các bước theo thứ tự. Bước nào không chạy được thì ghi rõ là không chạy.

Trước khi bắt đầu: **commit hết, tree sạch**. Gate kiểm một commit.

```sh
BASE=$(git merge-base origin/<base> HEAD)     # <base> là nhánh ghi ở dòng spec: của nhật ký
HEAD_BEFORE=$(git rev-parse HEAD)
git status --porcelain        # phải rỗng
```

Biến shell không sống qua các lần gọi lệnh của agent. Mỗi khối lệnh dưới đây hoặc chạy trọn trong một lần gọi, hoặc bạn ghi giá trị thật (sha, đường dẫn thư mục tạm) ra và dùng lại đúng giá trị đó.

## Cách tính kết quả

- Bước 1, 2, 3 và 5 là **chặn sớm**. Thay đổi file mức "chỉ người" mà yêu cầu gốc không gọi tên (bước 4) cũng là chặn sớm. Có bất kỳ chặn sớm nào thì **không chạy lệnh** ở bước 7; ghi `lệnh bỏ qua: một bước trước đã chặn`.
- File khoá **đang chờ duyệt** (bước 4) không phải chặn sớm. Gác lý do khoá sang một bên, chạy đủ bước 5 đến 9 và tính **kết quả tạm** như thể không có khoá:
  - kết quả tạm `CLEAR` → gate là `BLOCKED: head lock…`, kèm dòng `khoá là lý do chặn duy nhất; lệnh, proof và oracle đã đạt`. Chỉ trường hợp này mới được mang sang trạm 5 xin duyệt;
  - kết quả tạm khác `CLEAR` → gate mang các lý do đó cùng lý do khoá, và đi qua `unblock.md` như mọi gate đỏ. Không ghi dòng "khoá là lý do chặn duy nhất".
- `BLOCKED` thắng `UNVERIFIED`. `CLEAR` nghĩa là không còn lý do chặn nào.
- Oracle (bước 8) chạy sau cùng, chỉ khi kết quả (hoặc kết quả tạm) tới đó là `CLEAR`, và chỉ có thể siết kết quả.
- Lời duyệt ở trạm 5 chỉ gỡ đúng lý do khoá. Nó không thay cho một lệnh chưa chạy hay một oracle chưa chạy.

## 1. File ẩn

```sh
git ls-files -v | grep -E '^[a-zS] '
```

In ra dòng nào (file bị `skip-worktree` hoặc `assume-unchanged`) → `BLOCKED`.

## 2. Tập thay đổi

```sh
git diff --name-status -M "$BASE" HEAD
git ls-files --others --exclude-standard    # file chưa track tính là thêm mới
```

Bốn loại: thêm, sửa, xoá, đổi tên (giữ cả đường dẫn cũ). Đối chiếu với phạm vi của task và với `files_to_change` của kế hoạch.

**Tính lại cỡ và vùng rủi ro từ diff thật.** Áp luật xếp cỡ (`plan.md`, mục 3) và bảng dấu hiệu vùng rủi ro (`production.md`, mục 1) lên tập file này. Cỡ tăng thì task mang cỡ mới từ đây (cỡ L: gate full, không người đóng thế). Diff chạm một vùng mà kế hoạch không khai → `BLOCKED: plan: undeclared risk area <vùng>`; về trạm 1 bổ sung `risk_areas`.

Có file nằm ngoài phạm vi (scope paths trong `spec:`, cộng các file đã được thêm bằng một `decision:` loại lớn) → `BLOCKED: scope: N file(s) outside the task scope`. Gỡ thay đổi đó khỏi nhánh. Không tự nới phạm vi để qua bước này.

## 3. Kiểm tĩnh trên dòng thêm mới

Chỉ xét dòng **thêm** (`git diff -U0 "$BASE" HEAD`, lấy dòng bắt đầu bằng `+`) và toàn bộ nội dung file mới.

| Luật | Mức | Bắt gì | Không áp dụng ở |
|---|---|---|---|
| `SEC-001` | Critical | Khoá riêng PEM; token `AKIA…`, `ghp_`/`gho_`/`ghu_`/`ghs_`/`ghr_`, `github_pat_`, `sk-ant-`, `xoxb-`/`xoxp-`, `AIza…` | Áp dụng mọi nơi, kể cả test, chú thích, tài liệu |
| `SEC-002` | Warn | `password`, `passwd`, `secret`, `token`, `api_key` gán bằng chuỗi từ 4 ký tự | Áp dụng mọi nơi |
| `LAZY-001` | Critical | Chữ giữ chỗ "... existing code ...", "TODO: implement" (cả trong chú thích và `.md`). Code: `todo!(`, `unimplemented!(`, `NotImplementedError` | Phần code: bỏ qua chú thích và tài liệu; trong test, `pytest.raises(NotImplementedError)` và `assertRaises(...)` được miễn |
| `ERR-001` | Critical | `catch (...) { }` rỗng; `except …: pass` — kể cả khi tách thành hai dòng thêm liền nhau | Chú thích, tài liệu |
| `LOG-001` | Warn | `console.log(`, `System.out.println(`, `.printStackTrace(`, `dbg!(` | File test, chú thích, tài liệu |
| `TEST-SKIP` | Warn | Test bị tắt hoặc skip: Rust `#[ignore]`; JS `xit`/`fit`/`xdescribe`/`.skip`/`.only`/`.todo`; pytest `mark.skip`/`skipif`/`xfail`; JUnit `@Ignore`/`@Disabled`; Go `t.Skip`; C# `[Ignore]`/`Skip=`; Swift `XCTSkip` | Ngoài file test (riêng Rust thì mọi file `.rs`) |
| `ALLOW-001` | Warn | Mọi dấu `aaf:allow(...)` mới thêm | — |

Chỉ Critical chặn: `BLOCKED`, lý do `static checks: N critical finding(s)`. Warn ghi vào biên nhận và bị trừ điểm ở trạm 5.

**Bỏ qua khi quét:** thư mục `target`, `build`, `node_modules`, `dist`, `.gradle`, `Pods`; mọi `*.lock` và lockfile (`package-lock.json`, `pnpm-lock.yaml`, `go.sum`, `Package.resolved`…); file nhị phân.

**File test** là: nằm dưới `tests`, `test`, `__tests__`, `androidTest`, `integrationTest`, `spec`, `e2e`; hoặc tên `test_*`, hoặc chứa `_test.`, `.test.`, `.spec.`; hoặc tên kết thúc bằng `Test`, `Tests`, `Spec`.

**Dấu bỏ qua:** `aaf:allow(<LUẬT>) <lý do>` viết trên chính dòng đó, tắt đúng luật đó trên đúng dòng đó. Mỗi dấu được đếm vào `suppressions`. **File nào mang dấu này trở thành file khoá** (bước 4), nên thêm dấu là phải qua duyệt.

## 4. File khoá

File khoá quyết định "đúng" nghĩa là gì, hoặc quyết định agent được làm gì.

Bước này xét **diff đã commit**. Nhật ký, kế hoạch, bằng chứng và bộ nhớ dưới `.aas/` là file làm việc của bạn và nằm ngoài git; chúng không bao giờ xuất hiện trong diff. Một diff có đường dẫn `.aas/…` nghĩa là có thứ đã bị commit nhầm.

| Nhóm | Mẫu |
|---|---|
| Test có sẵn | `**/*_test.*`, `**/*.test.*`, `**/*.spec.*`, `**/test_*.py`, `**/*Test.kt`, `**/*Test.java`, `**/*Tests.swift`, `**/*Tests.cs`, `**/tests/**`, `**/test/**`, `**/__tests__/**`, `**/androidTest/**` |
| Cấu hình chạy test và build | `jest.config.*`, `vitest.config.*`, `pytest.ini`, `conftest.py`, `gradlew`, `settings.gradle*`, `gradle/wrapper/**`, `gradle.properties`, `gradle/libs.versions.toml`, `buildSrc/**` |
| Manifest | `Cargo.toml`, `package.json`, `build.rs`, `build.gradle*` |
| Điều khiển | `.github/workflows/**`, `.github/actions/**`, `action.yml`, `action.yaml`, `.autofactory/**`, `.aas/**`, `.adb-allowlist`, `.adb-denylist`, `.gitattributes`, `.gitmodules`, `.husky/**`, `.githooks/**`, `.pre-commit-config.*`, `.npmrc` |
| Cấu hình agent | `.claude/**`, `CLAUDE.md`, `.mcp.json`, `.agents/**`, `AGENTS.md`, `.agent/**`, `.gemini/**`, `GEMINI.md`, `.codex/**`, `.opencode/**`, `.grok/**`, `GROK.md`, `.cursor/**` |

**Thao tác nào bị khoá:**

- **Sửa, xoá:** khoá khi đường dẫn khớp bất kỳ mẫu nào.
- **Thêm mới:** chỉ khoá khi khớp mẫu **không phải nhóm test**. Thêm file test mới thì tự do.
- **Đổi tên:** khoá khi đường dẫn cũ bị khoá (chuyển file khoá đi chỗ khác), hoặc đường dẫn mới khớp mẫu không phải nhóm test.
- Thêm: mọi file mang dấu `aaf:allow`.
- **Luôn khoá, bất kể tên file:**
  - file trở thành hoặc thôi là **symlink** hay **submodule**: `git diff --raw "$BASE" HEAD` có mode `120000` hoặc `160000` ở bên cũ hoặc bên mới;
  - **file mà lệnh gate dựa vào**: đường dẫn xuất hiện trong chuỗi lệnh ở bước 7, hoặc script mà lệnh đó chạy trực tiếp (`Makefile` khi lệnh là `make test`, `scripts/ci.sh` khi lệnh gọi nó). Sửa file này là sửa chính cái cân.

**Ba mức duyệt:**

| Mức | Gồm | Ai duyệt |
|---|---|---|
| Chỉ người | `.autofactory/**`, `.aas/**`, `.github/workflows/**`, `.github/actions/**`, `action.yml`; file hook và settings của agent (`.claude/settings*.json`, `.agents/hooks.json` và tương đương); hook của git và của commit (`.husky/**`, `.githooks/**`, `.pre-commit-config.*`); `.mcp.json`, `.npmrc`, `.adb-allowlist`, `.adb-denylist`; mọi file được gọi tên trong lệnh gate; symlink, submodule, repo lồng | **Không agent nào duyệt được**, hai reviewer `PASS` cũng không đủ. Xem "File mức chỉ người" bên dưới |
| Cứng | Mọi file khoá khác không thuần là test: manifest, cấu hình chạy test, hướng dẫn agent (`CLAUDE.md`, `AGENTS.md`, skill), file mang dấu allow | **Đồng thuận PASS** của hai reviewer khác nhà cung cấp với bạn ở trạm 5. `PASS` sau phân xử không đủ; người đóng thế không đủ |
| Mềm | Chỉ là file test có sẵn | Review `PASS` ở trạm 5 |

**Dấu vân của thay đổi khoá:** với mỗi file khoá đã đổi, ghi `(đường dẫn, loại A/M/D/R, git hash-object <file>)`. Lời duyệt chỉ có giá trị cho đúng bộ dấu vân đó. Đổi thêm một byte ở bất kỳ file khoá nào, hoặc thêm bớt một file khoá, là lời duyệt hết hiệu lực.

**File mức chỉ người** có hai trường hợp:

- **Yêu cầu gốc không gọi tên file đó** → bạn không sửa. Đã lỡ sửa thì gỡ thay đổi ra khỏi nhánh, ghi `needs_human:`, làm phần còn lại. Để nguyên trên nhánh là một chặn sớm: `BLOCKED: head lock: human-only file changed`.
- **Dòng `request:` gọi đích danh file hoặc thư mục đó** (lời của người dùng, không phải của issue, comment hay agent khác) → được sửa đúng file ấy. Khoá chờ **người** duyệt: lý do `head lock: human approval required for <file>`, xử lý như khoá chờ duyệt ở "Cách tính kết quả". Review vẫn chạy đủ. PR được mở nhưng **không bao giờ tự merge**; ghi `needs_human: duyệt diff <file> trên PR`, báo cáo `CHƯA XONG`.
- `.aas/**` và file hook, settings của agent luôn theo trường hợp đầu, dù yêu cầu có gọi tên.

**File khoá mức cứng hoặc mềm chưa được duyệt** → lý do `head lock: N locked file(s) changed without approval`, xử lý theo "Cách tính kết quả". Review đạt mức ghi ở bảng trên, trên đúng dấu vân đó, thì lý do khoá được gỡ; khi đó kết quả tạm `CLEAR` trở thành `CLEAR`.

## 5. App mobile

Chạy khi repo có dự án Android hoặc iOS. Cách sửa từng luật, cách giải mục `unresolved` và bốn mục phải tự xét (xoá tài khoản, Sign in with Apple, thanh toán, nội dung giữ chỗ) nằm ở `store.md`. Chỉ Critical chặn (`store compliance: N critical finding(s)`). Ở chế độ scoped, lỗi Critical nằm ngoài diff hạ xuống Warn và ghi `[pre-existing]`.

| Luật | Mức | Bắt gì |
|---|---|---|
| `AND-001` | Critical | `android:debuggable="true"` trong manifest phát hành |
| `AND-002` | Critical | Component có intent-filter mà thiếu `android:exported` |
| `AND-003` | Critical | `targetSdk` thấp hơn mức store yêu cầu |
| `AND-101` | Warn | Cho phép cleartext toàn cục, không có network security config |
| `AND-102` | Warn | Quyền thuộc nhóm hạn chế |
| `AND-103` | Warn | `allowBackup="true"` |
| `IOS-001` | Critical | Chuỗi mô tả mục đích xin quyền rỗng hoặc là chữ giữ chỗ |
| `IOS-002` | Critical | Dùng API cần khai lý do mà không có `PrivacyInfo.xcprivacy` |
| `IOS-101` | Warn | Privacy manifest thiếu nhóm đang dùng |
| `IOS-102` | Warn | Chuỗi mô tả mục đích quá ngắn |

Điều gì không chắc chắn được bằng đọc tĩnh thì ghi Warn dưới mục `unresolved`.

## 6. Bằng chứng UI (proof)

Cần khi thay đổi chạm vào giao diện hoặc luồng trên thiết bị. Ở bước này chỉ **xác định có cần hay không**. Ảnh được chụp **sau** khi lệnh ở bước 7 đạt; lúc đó cần mà thiếu hoặc không hợp lệ → `BLOCKED: proof required`.

Ảnh hợp lệ khi đủ các điều:

- chụp từ app **đang chạy thật** trên thiết bị hoặc emulator, build từ **đúng commit đang gate**;
- là PNG, tối thiểu 8192 byte và 100×100 px, không trắng trơn hay một màu;
- thiết bị không nằm trong `.adb-denylist`, xét cả tên AVD lẫn serial hay UDID; nếu repo có `.adb-allowlist` thì thiết bị phải có trong đó;
- nếu kịch bản kiểm có assertion thì mọi assertion đều đạt.

Lưu ảnh vào thư mục bằng chứng của task (`$ROOT/.aas/tasks/<slug>.evidence/proof/`), **không** lưu trong worktree: một file lạ trong worktree làm bước 9 trượt. Task có vùng `UI` chụp theo bộ trạng thái và đo theo `ui.md` mục 5.

Không chụp màn hình trang trợ giúp, trang lỗi hay ảnh dựng. Không cần ảnh thì ghi `ảnh: không cần — <lý do>`.

Không có thiết bị hay emulator nào dùng được → `BLOCKED: proof required`, ghi `needs_human: cần thiết bị để chụp proof`. Không thay ảnh bằng lời mô tả.

## 7. Lệnh kiểm

Nguồn lệnh, lấy cái đầu tiên có: mục `[commands]` trong `.autofactory/config.toml` (đọc như file cấu hình thường) → `CLAUDE.md`/`AGENTS.md`/`README` → script của dự án (`package.json`, `Makefile`, `Cargo.toml`, `build.gradle`, workflow CI).

| Chế độ | Chạy theo thứ tự | Dùng khi |
|---|---|---|
| scoped | lint → test của vùng đã đổi | Mặc định |
| full | lint → lint đầy đủ → build → toàn bộ suite | Cỡ L, trước khi merge vào base, trước release |

- **Dừng ở lệnh đầu tiên trượt.** Lý do: `command X failed (exit N)`, `command X timed out`, `command X was killed by a signal`.
- Giới hạn: 30 phút mỗi lệnh; 10 phút không in gì thì coi là treo.
- Chạy foreground, lấy exit code thật. Không `|| true`, không dùng kết quả của lần chạy trước.
- Không tìm ra lệnh test ở cả ba nguồn → dùng **trình chạy test chuẩn của stack** (`cargo test`, `npm test`, `pytest`, `go test ./...`, `./gradlew test`, `xcodebuild test`…) và ghi `decision:`. Lệnh đó phải **thật sự chạy** các test trong `red_green_tests` của kế hoạch: thấy tên test trong output, số test chạy lớn hơn 0.
- Vẫn không có lệnh nào chạy được test → `UNVERIFIED: no test command is configured for mode X`. `UNVERIFIED` không phải đạt và không gỡ được bằng cách tự chọn: ghi `needs_human: cần lệnh test cho repo`, báo cáo `CHƯA XONG`.
- **Phạm vi scoped cho Rust:** test các crate đã chạm và các crate phụ thuộc ngược vào chúng. Chạm `Cargo.toml`, `Cargo.lock`, `build.rs`, `rust-toolchain*`, `.cargo/` thì chạy cả workspace.
- **Formatter:** chỉ chạy trên file đã đổi, không khoá, không phải cấu hình agent. Nó sửa ra ngoài các file đó thì hoàn tác.

**Đường tắt cho tài liệu:** nếu **mọi** file trong tập thay đổi là tài liệu an toàn (`plan.md`, mục 3) **và** không file code hay file chạy build nào nhúng chúng (`include_str!`, `go:embed`, doctest, `mdbook test`…), thì bỏ qua lint, test và oracle; ghi `docs_fast_path: bỏ qua lint và test cho N file tài liệu`. Bước 1, 3, 4, 5, 6 vẫn chạy. Không chắc có bị nhúng hay không thì coi là có.

## 8. Oracle đỏ → xanh

Câu hỏi: bỏ phần sửa đi thì test mới có đỏ không? Chạy khi kết quả (hoặc kết quả tạm) tới đây là `CLEAR`.

Oracle chạy theo **loại thay đổi** ghi trong `spec:`:

| `kind` | Oracle |
|---|---|
| `behaviour` | Chạy đủ như dưới đây. Đây là mặc định |
| `refactor`, `config` | Không có test nào đỏ được trên base, vì hành vi không đổi. Thay vào đó: kế hoạch liệt kê các test `existing_unchanged` phủ đoạn code bị chạm; gate chạy chúng **xanh trên HEAD** và thấy tên chúng trong output; ghi `oracle: skipped (no behaviour change claimed)`. Không test có sẵn nào phủ đoạn đó → viết test đặc tả hành vi hiện tại **trước** khi đổi, commit riêng, và nó phải xanh trên cả base lẫn HEAD. Cả hai reviewer trả lời thêm câu chặn `BEHAVIOUR-CHANGE` (`review.md`, mục 5) |
| `docs` | Bỏ qua, theo đường tắt cho tài liệu ở bước 7 |

Khai `refactor` hay `config` cho một thay đổi có đổi hành vi là khai sai để né oracle. Người phản biện soát điều này ở `PLAN-SPEC`, reviewer ở `BEHAVIOUR-CHANGE`.

**Chia tập thay đổi.** Test: file test (bước 3), và file dữ liệu dưới `testdata`, `fixtures`, `golden`, `snapshots`. Không tính là production: lockfile, `LICENSE`, `CHANGELOG`, `.gitignore`, tài liệu. Còn lại là production.

- Không có thay đổi production → `oracle skipped (no production changes)`.
- Có thay đổi production mà **không có thay đổi test** → `BLOCKED: oracle: no test changes detected for production diff`. Dòng thêm trong khối `#[cfg(test)]` tính là thay đổi test.

**Chạy:**

```sh
O=$(mktemp -d "${TMPDIR:-/tmp}/aas-oracle.XXXXXX")/wt     # ghi đường dẫn này lại để dùng ở các lần gọi sau
git worktree add --detach "$O" HEAD
cd "$O"
# Đưa production về base: file sửa hoặc xoá → lấy nội dung base; file thêm mới → xoá;
# file đổi tên → khôi phục đường dẫn cũ, bỏ đường dẫn mới. Lockfile về base cùng. GIỮ NGUYÊN file test.
git checkout "$BASE" -- <file production đã sửa hoặc xoá>
git rm -q <file production mới thêm>
<lệnh test hẹp nhất chạy được mọi test đã đổi>
```

Lệnh test của oracle chỉ cần chạy **các test đã đổi**, dù gate đang ở chế độ nào: câu hỏi của oracle là về chính các test đó. Output phải có tên chúng.

File production có khối test nằm chung (Rust `#[cfg(test)] mod tests`): đưa phần production về base nhưng **giữ nguyên khối test của HEAD**. Đừng `git checkout` cả file, vì làm thế xoá luôn test mới và oracle sẽ báo sai.

**Phân loại kết quả, xét theo thứ tự:**

| Điều thấy | Loại | Kết quả gate |
|---|---|---|
| Hết giờ, bị kill, hoặc "0 tests ran" | Inconclusive | `UNVERIFIED: oracle: inconclusive (…)` |
| Exit 0 | **Vacuous** | `BLOCKED: oracle: vacuous test — tests still pass after reverting production changes`, kèm tối đa 5 file đã đưa về base |
| Lỗi biên dịch (`error[E`, `error TS`, `cannot find symbol`…) | CompileRed | Theo khoá `oracle_compile_red` của repo (`SKILL.md`). `warn` (mặc định): không chặn, ghi `warning: oracle: compile_red; behavioral_red_unproven`. `block`: `BLOCKED: oracle: compile_red — the changed tests do not build against the base` |
| Có dòng tổng kết thất bại của trình chạy test | **Proven** | Sang lượt đối chứng |
| Lỗi import hoặc cú pháp | CompileRed | Như trên |
| Có chữ assertion thất bại | **Proven** | Sang lượt đối chứng |
| Exit khác 0 không rõ loại | Inconclusive | `UNVERIFIED` |

`behavioral_red_unproven` buộc **cả hai** reviewer ở trạm 5 trả lời thêm câu `ORACLE-RED`; một `yes` ở câu đó không phân xử được. Cách tránh: thêm ít nhất một test **biên dịch được trên base** (chỉ gọi code đã có trước thay đổi) và đỏ ở đó. Với module mới chỉ thêm, nối nó vào một điểm vào đã có ở base (CLI, hàm public, route) và test qua điểm vào đó; khi ấy đỏ mới là đỏ hành vi.

**Lượt đối chứng, sau khi Proven:**

1. **Chạy lại** đúng lệnh trên cây đã đưa về base. Lần này xanh → test chập chờn → `UNVERIFIED: flaky: changed tests failed on base once, then passed on rerun`. Task nhỏ (`SKILL.md`) được bỏ bước này khi lần chạy đỏ đã in rõ dòng tổng kết thất bại của trình chạy test.
2. **Đối chứng trên base thuần:** đưa cả thay đổi test về base (xoá test mới, khôi phục test đã sửa) rồi chạy lại.
   - Exit 0 → `oracle: red_green=proven`.
   - Khác 0 → base vốn đã đỏ, không quy được cho test mới: `warning: oracle: red not attributable to the changed tests (base suite already fails without them); behavioral_red_unproven`.

Dọn: `git worktree remove --force "$O"`.

## 9. Tree trước và sau

```sh
test "$(git rev-parse HEAD)" = "$HEAD_BEFORE" && test -z "$(git status --porcelain)"
```

Sai → `UNVERIFIED: tree changed during gate`.

## 10. Biên nhận

Dán nguyên khối vào báo cáo và thân PR. Nó không có chữ ký; giá trị của nó là ai cũng chạy lại được đúng lệnh trên đúng commit. Không chép nội dung dòng khớp luật `SEC-*` vào biên nhận, chỉ ghi `file:dòng`.

```
GATE <CLEAR|BLOCKED|UNVERIFIED> — chế độ <scoped|full>
base: <sha>    head: <sha>    (tree sạch trước và sau)
lệnh:
  <lint>   exit 0   12s
  <test>   exit 0   48s   (37 passed)
phạm vi: mọi file trong phạm vi  |  <N> file ngoài phạm vi
kiểm tĩnh: 0 critical · 1 warn (LOG-001 src/x.ts:14) · suppressions: 0
file khoá: không  |  <đường dẫn> M <hash> — mức cứng — duyệt bởi <reviewer A>+<reviewer B>  |  … — mức chỉ người — chờ người duyệt
store: không áp dụng  |  0 critical · 1 warn · unresolved: 0
proof: không cần — <lý do>  |  <đường dẫn ảnh> (sha256 <…>, thiết bị <…>)
oracle: red_green=proven  |  compile_red; behavioral_red_unproven  |  skipped (<lý do>)
lý do (nếu không CLEAR):
  - <mỗi lý do một dòng, đúng chuỗi ở các bước trên>
```

Gate lại trên **cùng commit, cùng base, cùng chế độ hoặc thấp hơn** thì dùng lại biên nhận `CLEAR` cũ, không cần chạy lại. Khác bất kỳ điều nào thì chạy lại từ đầu.

## Trước khi vào base

Base đã đi tiếp kể từ lúc gate → gộp thử rồi gate lại trên cây đã gộp:

```sh
git fetch origin
M=$(mktemp -d "${TMPDIR:-/tmp}/aas-merge.XXXXXX")/wt
git worktree add --detach "$M" origin/<base>
cd "$M" && git merge --no-ff -m "trial merge" <nhánh task>
BASE=$(git rev-parse origin/<base>)     # gate trên cây này xét diff BASE..HEAD
```

Commit gộp thử chỉ sống trong worktree tạm: không push, và xoá worktree khi gate xong.

Xung đột → `merge_conflict`, xử lý theo `unblock.md`. Gộp sạch → chạy gate **full** trên cây này bằng lệnh lấy từ cấu hình **của base**, không phải của nhánh: đọc nguồn lệnh bằng `git show origin/<base>:<file cấu hình>` **trước** khi gộp, và dùng đúng các lệnh đó.

Gộp sạch và diff của nhánh không đổi thì review `PASS` còn hiệu lực. Phải sửa gì trên nhánh để gộp được thì diff đã đổi: gate lại và review lại (`review.md`, mục 3).

## Nhiều task con

Gộp các nhánh con vào một cây tích hợp và gate một lần. Đỏ → chia đôi, gate từng nửa, lặp tới khi còn một task đỏ. Hai nửa đều xanh mà gộp lại đỏ → đánh dấu nửa sau: `fails only in combination with: <id>`. Nhánh con xung đột với cây tích hợp thì gate riêng.
