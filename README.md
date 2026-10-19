# 照片手帐 Skill

从本地真实照片中选择 5 至 10 张，制作照片手帐、生活照片拼贴和 Plog。支持满版照片背景、中心环绕或交错布局、形状蒙版、混合边框与可选多行配文，先预览确认，再导出成品。

当前版本：`0.6.2`。

## Skill 文件

完整 Skill 位于 [artistic-photo-collage-postcard](artistic-photo-collage-postcard/) 目录：

- [SKILL.md](artistic-photo-collage-postcard/SKILL.md)：Agent 工作流与输入边界。
- [README.md](artistic-photo-collage-postcard/README.md)：使用方式、运行要求与限制。
- [MANIFEST.json](artistic-photo-collage-postcard/MANIFEST.json)：版本及依赖声明。
- `scripts/`：本地合成、自检与打包脚本。
- `references/`：视觉规则、参数说明及布局参考。
- `eval/`：使用合成图片的回归测试。

## 运行

需要 Python >=3.9 和 Pillow >=11.3,<12。进入 Skill 目录后执行：

```powershell
cd artistic-photo-collage-postcard
python -m pip install "Pillow>=11.3,<12"
python -B scripts/selfcheck.py
python -B -m unittest discover -s eval -p "test_*.py" -v
```

照片检查、预览与导出命令见 [使用说明](artistic-photo-collage-postcard/README.md)。默认配文字体为方正舒体，需要本机提供；字体文件未随仓库分发。

本仓库保存 Skill 源文件。用户照片、任务输出、平台凭据与提交回执不随仓库分发。Manifest 保留本地草稿发布者信息，GitHub 托管不代表已通过平台审核或已发布到 Skill 市场。
