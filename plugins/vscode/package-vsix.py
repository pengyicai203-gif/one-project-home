#!/usr/bin/env python3
"""VS Code/Cursor 扩展 VSIX 打包(纯标准库,无需 npm/vsce)。

用法: python3 package-vsix.py [--out 目录]
产物: ai-workspace-manager-<version>.vsix,可在 VS Code/Cursor 里
「扩展 → … → 从 VSIX 安装」离线安装;上架市场需另走官方发布流程
(账号/签名),本脚本不冒充已上架。
"""
from __future__ import annotations
import argparse
import sys
import json
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent

CONTENT_TYPES = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="json" ContentType="application/json"/>
  <Default Extension="js" ContentType="application/javascript"/>
  <Default Extension="md" ContentType="text/markdown"/>
  <Default Extension="vsixmanifest" ContentType="text/xml"/>
</Types>
"""

README = """# AI Workspace Manager(VS Code / Cursor 扩展)

查统一工作区索引、看状态、健康检查、归档下载目录。
敏感工作区只显示计数,不显示名称/路径与任何密码。

安装:扩展面板右上角「…」→「从 VSIX 安装」选择本 .vsix 文件。
配置:设置里搜 aiWorkspaceManager,填统一工作区路径与 awm.py 路径。
"""


def vsixmanifest(pkg: dict) -> str:
    name = escape(pkg["name"])
    publisher = escape(pkg.get("publisher", "ai-workspace-manager-prototype"))
    version = escape(pkg["version"])
    display = escape(pkg.get("displayName", pkg["name"]))
    desc = escape(pkg.get("description", ""))
    engine = escape(pkg.get("engines", {}).get("vscode", "^1.85.0"))
    return f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}"/>
    <DisplayName>{display}</DisplayName>
    <Description xml:space="preserve">{desc}</Description>
    <Categories>Other</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{engine}"/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value=""/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value=""/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace"/>
      <Property Id="Microsoft.VisualStudio.Code.LocalizedLanguages" Value=""/>
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code"/>
  </Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true"/>
  </Assets>
</PackageManifest>
"""


def build(out_dir: Path) -> Path:
    pkg = json.loads((HERE / "package.json").read_text(encoding="utf-8"))
    for field in ("name", "version", "main"):
        if not pkg.get(field):
            raise SystemExit(f"package.json 缺字段 {field},先补齐再打包")
    main_file = HERE / pkg["main"].lstrip("./")
    if not main_file.is_file():
        raise SystemExit(f"入口文件不存在:{main_file}")
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{pkg['name']}-{pkg['version']}.vsix"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("extension.vsixmanifest", vsixmanifest(pkg))
        z.writestr("extension/package.json",
                   json.dumps(pkg, ensure_ascii=False, indent=2))
        z.write(main_file, "extension/" + main_file.name)
        z.writestr("extension/README.md", README)
    return out


def main():
    for _s in (sys.stdout, sys.stderr):  # Windows cp1252 中文 print 防崩
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="打包 VS Code/Cursor 扩展为 .vsix(标准库,免 npm)")
    ap.add_argument("--out", default=str(HERE / "dist"), help="输出目录,默认 plugins/vscode/dist")
    args = ap.parse_args()
    out = build(Path(args.out).expanduser())
    print(f"已打包:{out} ({out.stat().st_size} 字节)")
    print("安装:VS Code/Cursor 扩展面板「…」→「从 VSIX 安装」选择该文件。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
