# AutoAgentSkill

Quy trình làm việc của [AutoAgentFactory](https://github.com/ToanMobile/AutoAgentFactory) (aaf), đóng thành một skill để agent tự chạy theo, không cần cài binary `aaf`.

Ba agent xoay vòng: **Claude Code**, **Grok CLI**, **Antigravity CLI**. Agent nào nhận task thì là người viết; hai agent còn lại phản biện kế hoạch, audit code và bỏ phiếu cho các quyết định lớn. Người viết không bao giờ tự duyệt việc của mình.

## Skill làm gì

Mỗi yêu cầu thay đổi code đi qua các trạm:

| Trạm | Việc | File |
|---|---|---|
| 0 | Chốt spec: việc, phạm vi, tiêu chí nghiệm thu, ưu tiên | `SKILL.md` |
| 1 | Kế hoạch có phản biện, tự kiểm tất định, tính hội tụ | `references/plan.md` |
| 2–3 | Worktree riêng, test RED→GREEN, sửa nguyên nhân gốc | `SKILL.md` |
| 4 | Gate: file ẩn, kiểm tĩnh, file khoá, store, lệnh kiểm, oracle đỏ→xanh | `references/gate.md` |
| 5 | Review kép mù, checklist có/không, 7 chuẩn vàng, phân xử | `references/review.md` |
| 6–8 | PR, chờ CI, báo cáo nghiệm thu, bộ nhớ repo | `references/handover.md` |
| — | Thang gỡ kẹt T1–T5, ngân sách, làm tiếp sau khi phiên chết | `references/unblock.md` |
| — | Cách ba agent gọi nhau ở chế độ chỉ đọc, phiếu bầu, người đóng thế | `references/reviewers.md` |
| — | Chuẩn production theo vùng rủi ro: dữ liệu, API, hiệu năng, độ tin cậy, quan sát, bảo mật, dữ liệu cá nhân, tiền, rollout, dependency | `references/production.md` |
| — | UI/UX: bốn trạng thái màn hình, tiếp cận, vùng chạm, token, chụp và đo sau khi render | `references/ui.md` |
| — | App mobile: luật store, cách sửa, bốn mục tự xét | `references/store.md` |

Agent **tự quyết 100%**: không dừng hỏi giữa chừng. Mỗi lựa chọn được ghi lại và hiện trong báo cáo ở mục "Câu hỏi và quyết định" (câu hỏi, các phương án, ai bỏ phiếu cho gì, đã chọn gì, vì sao). Việc chỉ người làm được thì agent làm hết phần còn lại và liệt kê ở mục "Cần người".

## Yêu cầu

- `git`, `bash`, `python3`.
- Ít nhất hai trong ba CLI đã đăng nhập: `claude`, `grok`, `agy`. Đủ cả ba thì review mới thật sự độc lập.
- `gh` nếu muốn agent mở PR.

## Cài vào một repo

```sh
git clone git@github.com:ToanMobile/AutoAgentSkill.git
cd /đường/dẫn/tới/repo-của-bạn
/đường/dẫn/tới/AutoAgentSkill/install.sh
```

Script chép skill vào ba thư mục để cả ba agent cùng đọc một bản:

```
.claude/skills/auto-agent-skill/     Claude Code, Grok
.agents/skills/auto-agent-skill/     Grok, Antigravity
.agent/skills/auto-agent-skill/      Antigravity (bố cục cũ)
```

Commit các thư mục này để cả nhóm dùng chung. Chạy lại script để cập nhật; bản bạn đã sửa tay sẽ không bị ghi đè nếu không có `--force`.

### Tuỳ chọn

| Lệnh | Tác dụng |
|---|---|
| `install.sh --repo <đường dẫn>` | Cài vào repo khác thư mục hiện tại |
| `install.sh --host claude,agents` | Chỉ ghi một số thư mục |
| `install.sh --activate` | Thêm luật luôn-bật vào `CLAUDE.md`, `AGENTS.md` (và `GEMINI.md` nếu có), cùng một hook nhắc việc của Claude Code trong `.claude/settings.json` |
| `install.sh --global` | Cài vào thư mục skill của người dùng thay vì một repo |
| `install.sh --global --link` | Như trên nhưng tạo symlink tới bản checkout này, sửa ở đây là có hiệu lực ngay |
| `install.sh --uninstall` | Gỡ đúng những gì script đã thêm |
| `install.sh --dry-run` | Chỉ in ra việc sẽ làm |

Mã thoát: `0` xong, `1` lỗi tham số hoặc môi trường, `3` có bản đã sửa tay nên được để nguyên.

## Tự kích hoạt

Không có `--activate`, agent dùng skill khi mô tả của skill khớp với yêu cầu, hoặc khi bạn gõ `/auto-agent-skill`. Có `--activate`, mỗi phiên đều được nhắc rằng mọi thay đổi code phải theo skill.

Không tầng nào ép được model tuyệt đối: chúng đảm bảo model *được bảo*, không đảm bảo model *làm*.

## Cấu hình theo repo

File `.aas/config` ở gốc repo, do bạn tạo. Agent chỉ đọc, không sửa.

```
land: pr                    # mặc định: agent dừng ở PR đã mở
land: merge                 # agent tự merge khi báo cáo XONG, review PASS trên đúng diff, gate full CLEAR trên cây đã gộp, CI xanh, hai reviewer độc lập
standin: deny               # không bao giờ dùng người đóng thế cùng nhà cung cấp (mặc định: allow)
oracle_compile_red: block   # chặn gate khi test mới không biên dịch được trên base (mặc định: warn)
prod: always                # bật mọi vùng chuẩn production cho mọi task có code (mặc định: auto)
```

Dù đặt `land: merge`, task chạm migration trên dữ liệu thật, tiền, xác thực và phân quyền, loại dữ liệu cá nhân mới, hoặc phá hợp đồng API vẫn dừng ở PR để người bấm merge.

Thư mục `.aas/` cũng chứa nhật ký từng task, kế hoạch đã hội tụ, file trả lời gốc của các lượt phản biện, review và bỏ phiếu, và bộ nhớ của repo. Nó được thêm vào `.git/info/exclude`, không vào lịch sử git.

## Khác aaf ở đâu

Skill giữ quy trình và các luật của aaf, nhưng không có ba thứ mà chỉ một chương trình mới làm được:

- **Không sandbox, không hook chặn lệnh.** Các luật cứng do agent tự giữ.
- **Không biên nhận có chữ ký.** Biên nhận gate là văn bản; giá trị của nó là ai cũng chạy lại được đúng lệnh trên đúng commit.
- **Không có tiến trình nền.** Không hàng đợi task, không tự chạy 24/7; một phiên agent làm một task.

Vì thiếu sandbox, vài chỗ ở đây **chặt hơn** aaf: hook git, `.mcp.json`, `.npmrc` thuộc nhóm chỉ người được sửa; và agent không tự khởi động agent khác ở chế độ ghi.

## Bố cục

```
install.sh                      script cài
lib/                            phần xử lý file cấu hình của script
skills/auto-agent-skill/        skill: SKILL.md, references/ và scripts/
VERSION
```
