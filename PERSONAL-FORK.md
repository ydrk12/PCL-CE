# PCL CE 个人存档维护说明

本仓库由 ydrk12 独立维护，主要用于跟随上游并留存正式版，偶尔会有少量个人向修改。仓库保留上游作者署名及许可。
旧版曾因地区检测限制 Minecraft 下载、安装、修复及文件补全，因此有了这个 fork。上游现已删除地区检测，详情见[仓库首页的历史说明](.github/README.md#为什么有这个仓库)。

## 下载

本仓库的存档目前仅提供 Windows x64 和 ARM64 下载。各版本的来源和改动见对应 Release 的说明。
历史补丁版 v2.15.1 为 exe，需要对应架构的 .NET 10 Desktop Runtime。若要继续使用这个历史版本，可关闭启动器内置自动更新，以免程序被替换。
上游转为 ZIP 格式的版本须完整解压后使用，运行环境以对应上游版本的要求为准。

## 分支和同步

- `dev`：上游 dev 的原样镜像，使用快进更新；遇到非预期分歧时停止。
- `personal`：默认分支，跟随上游 dev，保留个人自动化、首页说明及个人改动。
- `v<版本>-regionfree.1`：沿用既有命名。发布说明会标明是上游版本存档，还是历史地区补丁版。

每小时第 17 分钟检查上游，自 2.15.1 起处理尚未发布的正式 Release，跳过草稿及预发布。
也可以在 Actions 中手动运行 `Personal sync and stable release`，留空 tag 自动补处理，指定 tag 重试。
不在没有变化时创建空提交。GitHub 可能延迟调度，长期无仓库活动也可能停用定时工作流。

## 存档与历史补丁

对已核对且无需地区补丁的正式版本，直接存档官方 Windows 安装包，并验证发布文件与官方文件的 SHA256 一致。
以下记录旧版仍有地区限制时的处理方式。

上游源码构建需要官方注入的登录等配置，本 fork 不持有这些配置。
因此发布程序读取官方正式版安装包，验证 GitHub 提供的 SHA256 后，只替换
`PCL.RestrictedFeaturePolicy.get_IsRestricted` 与 `Check(string, bool)` 的 IL 方法体。
2026-11-20 核对的 Avalonia 结构中，改为 Windows ZIP 内 `PCL.Launcher.dll` 的
`PCL.UI.Bridges.RestrictedFeaturesBridge.get_IsRestricted` 与实例 `Check(string)`，仍只改两个方法。
ZIP 中其他文件解压后的内容逐一校验不变；压缩包本身会重新打包。
其效果与每个 Release 附带的 `region-policy.patch` 相同；该附件按对应正式标签生成。
源码适配兼容已核对的 ModBase/Common/LauncherCommon 重命名、2026-11-01 提示接口重构、2026-11-04 统一地区提示及引用排序变化；未知逻辑变化仍会停止。
`.github/personal/region-policy.patch` 保留为最初 2.15.1 的历史参考，不再作为同步时的固定文本补丁。

补丁程序不执行或解密原程序，不提取登录凭据或配置内容；验证所有其他字节未改变。
旧 exe 仅接受 .NET bundle 6.0 和未压缩主程序集；新 zip 要求根目录唯一的 `PCL.Launcher.dll`。
两类均拒绝 ReadyToRun/强命名主程序集；未知源码逻辑或结构变化会停止发布。
补丁不修改微软登录、游戏所有权校验、文件哈希校验和路径保护。

每个 Release 附带源码补丁、SHA256SUMS、两个架构的验证报告及 provenance.json，
记录官方输入文件、上游提交、对应源码和输出哈希。修改后的文件不再适用上游签名。
自动验证覆盖结构、修改范围和方法返回行为；不宣称完成真实账号登录或完整游戏启动测试。
每次同步也构建补丁工具并执行全部兼容测试；个人维护工具通过独立 Directory.Build.props 保持 .NET 8 编译环境，避免继承上游启动器的语言版本要求。
新结构已用对应上游源码和可执行模拟程序集验证；上游尚未发布 Avalonia 正式版，真实正式包兼容性需在发布时再校验。
自上游开发提交 `152b548f` 起，已核对的地区策略始终允许下载。自动化对这组已核对的源码保留原样；若未来正式标签包含同一实现，发布时保留官方安装包字节，并校验输入和输出的 SHA256。
上游提交 `89bfb685` 已删除地区检测。包含该提交且没有旧地区策略文件的版本也原样同步，正式发布时同样保留官方安装包字节。

## 出错处理

补丁不适用、下载校验失败、测试失败或附件不完整时不发布正式版。
已发布版本不会被覆盖；中途失败的草稿可在重试时补全。
可在 GitHub 通知设置中启用 Actions 失败邮件，然后将失败运行链接交给 Codex 排查。
本流程不需要微软应用注册或上游的仓库 Secrets。

## 同步工作流文件的权限

默认 GITHUB_TOKEN 可以同步普通源码，但不能创建或更新 GitHub Actions 工作流文件。
当上游修改 `.github/workflows/` 时，需要在本 fork 配置 Actions secret `SYNC_TOKEN`。
推荐 fine-grained PAT：仅选择 `ydrk12/PCL-CE`，授予 Contents 与 Workflows 的读写权限，设置适当有效期。
将令牌直接保存到 GitHub Settings → Secrets and variables → Actions，不要写入源码或发到聊天。
工作流会在检出、分支/标签同步和发布时优先使用此令牌；未配置时回退到 GITHUB_TOKEN。
令牌缺失、过期或权限不足时仍会停止，不会删去上游工作流或强制覆盖分支。
