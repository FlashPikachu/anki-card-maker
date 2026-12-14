# Anki 例句制卡

在 Anki 桌面端粘贴英文例句，选择要学的词或短语，用 ChatGPT 订阅生成中文词义和译文，再保存成带语音的卡片。

## Windows x64 安装

1. 在 Anki 选择「工具 → 插件 → 从文件安装」，打开 `anki-card-maker-windows-x64.ankiaddon`，然后重启 Anki。
2. 打开「工具 → 例句制卡」，登录 ChatGPT 并授权使用可用的订阅额度。

完整版包含嵌入式 Python、登录验证组件、Piper、LAME 编码器和 LJSpeech 美式英语音色。安装后即可登录和离线配音。以前若在插件配置里手动填写过 `runtime_python`、`voice_model` 或 `ffmpeg`，将对应值清空即可切换到包内默认组件。

如果 Piper 配音失败，完整版会尝试用 Windows 已启用的美式英语语音生成同一段 MP3，音色可能不同。两种方式都失败时，预览会显示各自的失败阶段。

## 精简版安装

1. 在运行 Anki 的电脑上，使用 Python 3.10 或更高版本运行 `python3 setup_runtime.py`（Windows 可用 `py setup_runtime.py`）。脚本会安装独立的 Python 运行环境，并下载 Piper 美式英语音色。Linux 如缺少 `venv`，请先装系统发行版提供的 Python venv 软件包。
2. 在 Anki 的「工具 → 插件 → 从文件安装」选择 `anki-card-maker.ankiaddon`，然后重启 Anki。
3. 打开「工具 → 例句制卡」，点击「登录 ChatGPT」。在系统浏览器完成登录并授权使用可用的 ChatGPT 订阅额度，然后返回 Anki。

运行环境由安装脚本放在 `~/.local/share/anki-card-maker`。若使用自行安装的运行环境，可在 Anki 的插件配置中填写 `runtime_python`、`voice_model` 和可选的 `ffmpeg` 的绝对路径。修改配置后关掉制卡窗口再打开。首次安装插件或补齐依赖后，可以关闭并重新打开窗口。

### 浏览器已返回授权，Anki 仍显示未连接

浏览器提示「已收到 ChatGPT 授权」后，插件还需在本地验证登录凭据。如果 Anki 提示找不到 Python 或无法加载验证组件，Windows x64 可以重新安装完整版并检查自定义的 `runtime_python`。精简版请在 Anki 所在电脑执行安装命令，确认出现「ChatGPT 登录验证组件已安装」，再回到 Anki 点击「登录 ChatGPT」。

## 制卡和整理

- 「GPT 模型」默认为「自动选择」。登录后可从账号的模型列表手动选择，或点「刷新」重新加载。每次生成只提交当前例句和所选目标。
- 粘贴一句英文，选中一个词或连续短语，点「标记所选目标」和「生成卡片」。同一个词在句子中出现两次时，选择要标记的那一次。
- 选择保存的牌组。预览中可编辑词头、美式 IPA 音标、词性、义项、译文和单词来源，也能分别试听词头和整句。保存后，音标在卡片背面的词头下方，单词来源显示在卡片底部区域。修改原句后重新标记目标。换了目标词时，重新生成词义和译文。
- 在 Anki 新建牌组后，打开「例句制卡」并选中该牌组。空牌组的第一张卡默认使用纸质书页样式，后续制卡会沿用该样式。已有卡片继续使用各自的笔记类型。纸质书页样式来自仓库里的 `anki-common-editorial-paper.css`，安装包已包含这份文件。
- 升级后首次保存新卡时，插件会为已有的「例句制卡」与「例句制卡 · 纸质书页」笔记类型自动补齐 `IPA`、`Origin` 字段并同步更新样式。旧卡的新字段初始为空，可以在 Anki 浏览器里手动填写。
- 如果在多台设备复习，第一次用新版保存前请先同步各设备的复习进度。添加字段后，Anki 可能要求一次单向同步。[Anki 同步说明](https://docs.ankiweb.net/manual/syncing#conflicts)
- 点击「保存到 Anki」。查重覆盖当前收藏，重复时可以在浏览器查看已有卡，或确认继续新增。关闭带草稿的窗口会提示是否丢弃。
- 卡片编号例如 `take-off-a3f8c2`，保存后固定。浏览器可启用「排序字段」列按编号排序，也可用 `CardNumber:take-off-*` 按前缀搜索。
- 如果先保存了缺音频的卡，在浏览器只选中一张笔记，使用「编辑 → 例句制卡：补齐所选卡片音频」。检查 Anki 的媒体同步设置，待卡片及媒体同步后，就能在手机离线点播。自动播放随牌组选项设置。

## 数据和依赖

生成时，插件把当前例句和目标位置发送给 OpenAI。OAuth 凭据存在本机用户目录 `~/.config/anki-card-maker`，Unix 系统使用仅文件所有者可读写的权限。可通过制卡窗口中的「退出」解除本地会话，或从 ChatGPT 设置断开连接。语音由本机的 Piper 生成。遇到生僻异读词时请先试听。[Piper 项目](https://github.com/OHF-Voice/piper1-gpl)

## 在 GitHub 发布安装包

在仓库的 GitHub Releases 页面选择「Draft a new release」，用包含发布工作流的提交创建或选择标签，然后点「Publish release」。在 Actions 中可以查看构建进度。构建完成后，Release 的 Assets 会出现 Windows x64 完整版 `anki-card-maker-windows-x64.ankiaddon` 和精简版 `anki-card-maker.ankiaddon`。

此流程要求仓库关闭 GitHub 的 Immutable releases。启用该设置的仓库需要在 Release 草稿阶段上传附件。

## 从源码打包

Windows x64 完整版在仓库根目录用以下命令构建。构建机器需要 Python 3.10+、uv 和网络访问，安装插件的电脑直接使用生成的安装包。

```sh
python3 build_windows_addon.py
```

精简版在仓库根目录用以下命令构建。

```sh
python3 build_windows_addon.py --slim
```
