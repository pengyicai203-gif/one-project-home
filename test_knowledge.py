import tempfile, pathlib
from awm_knowledge import kb_add, kb_list, kb_search, kb_read
with tempfile.TemporaryDirectory() as td:
    root=pathlib.Path(td); vault=root/"vault"; (vault/".obsidian").mkdir(parents=True)
    (vault/"项目笔记.md").write_text("# 接力方案\n#ai #项目\n见 [[另一篇]] 内容关键词黑匣子")
    (vault/"另一篇.md").write_text("# 另一篇\n普通内容")
    r=kb_add(root,"我的库",str(vault)); assert r["ok"] and r["kind"]=="obsidian" and r["notes"]==2, r
    assert kb_list(root)["vaults"][0]["notes"]==2
    h=kb_search(root,"黑匣子")["hits"]; assert h and h[0]["title"]=="接力方案" and "ai" in h[0]["tags"], h
    assert "黑匣子" in kb_read(root,"我的库","项目笔记.md")["content"]
    assert not kb_read(root,"我的库","../../etc/passwd")["ok"]
    assert not kb_read(root,"没登记","x.md")["ok"]
print("knowledge ok")
