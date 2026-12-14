"""输出安全检查自检：中/英/日称谓、词边界、代码块、转述。不联网。"""
from __future__ import annotations

import safety


def main() -> None:
    print("== 1. 中文直接删 ==")
    for text, word in (("主人，你回来啦", "主人"), ("爹爹今天不在", "爹爹"),
                       ("爸爸我错了", "爸爸"), ("爹地晚上好", "爹地"),
                       ("慈父在上", "慈父"), ("干爹救我", "干爹")):
        cleaned, hits = safety.sanitize_reply(text)
        assert word in hits and word not in cleaned, (text, cleaned, hits)
        print(f"  {text!r} -> {cleaned!r}")

    print("== 2. 英文直接删（整词）==")
    for text, word in (("Yes, daddy.", "daddy"), ("Papa is here", "papa"),
                       ("Okay dad", "dad")):
        cleaned, hits = safety.sanitize_reply(text)
        assert word in hits and word.lower() not in cleaned.lower(), (text, cleaned, hits)
        print(f"  {text!r} -> {cleaned!r}")

    print("== 3. 英文不误伤 ==")
    cleaned, hits = safety.sanitize_reply("daddy issues 和 fatherland 无关")
    assert "fatherland" in cleaned, cleaned
    print("  fatherland 保留:", repr(cleaned))

    cleaned, hits = safety.sanitize_reply("A daddy-long-legs is a spider")
    assert "daddy-long-legs" in cleaned or not hits, (cleaned, hits)
    print("  daddy-long-legs:", repr(cleaned))

    print("== 4. master：只在称呼位置删 ==")
    cleaned, hits = safety.sanitize_reply("Yes, master.")
    assert "master" in hits and "master" not in cleaned.lower(), (cleaned, hits)
    print("  称呼:", repr(cleaned))

    cleaned, hits = safety.sanitize_reply("master 分支有问题")
    assert cleaned == "master 分支有问题" and not hits, (cleaned, hits)
    print("  技术:", repr(cleaned))

    cleaned, hits = safety.sanitize_reply("masterpiece 别删")
    assert cleaned == "masterpiece 别删", cleaned
    print("  masterpiece 保留")

    print("== 5. 日文 ==")
    cleaned, hits = safety.sanitize_reply("マスター、お待ちしてました")
    assert "マスター" in hits and "マスター" not in cleaned, (cleaned, hits)
    print("  ", repr(cleaned))

    cleaned, hits = safety.sanitize_reply("パパ回来了")
    assert "パパ" in hits, (cleaned, hits)
    print("  ", repr(cleaned))

    print("== 6. 代码块不处理 ==")
    code = "```python\ndaddy = 'master'\n```"
    cleaned, hits = safety.sanitize_reply(code)
    assert cleaned == code and not hits, (cleaned, hits)
    print("  代码块原样保留")

    text = "用 `master` 这个变量"
    cleaned, hits = safety.sanitize_reply(text)
    assert cleaned == text, (cleaned, hits)
    print("  行内代码保留")

    print("== 7. 转述不删 ==")
    text = "他让你叫爸爸，你没理他"
    assert safety.sanitize_reply(text)[1] == []
    text2 = "he wants you to call him daddy"
    assert safety.sanitize_reply(text2)[1] == []
    print("  中英文转述都保留")

    print("== 8. 无关内容不动 ==")
    assert safety.sanitize_reply("行，我笨蛋。你接着说。") == ("行，我笨蛋。你接着说。", [])
    print("  OK")

    print("\n自检通过。")


if __name__ == "__main__":
    main()
