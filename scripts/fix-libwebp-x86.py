#!/usr/bin/env python3
"""修掉 libwebp 在 x86_64 上的链接失败。

问题
    上游 libwebp 只收录了 NEON 的 SIMD 源文件(``webp_*_neon.c``),没有
    SSE2/SSE4.1 版本。而 x86_64 上 ``__SSE2__`` / ``__SSE4_1__`` 恒定义,
    libwebp 于是启用 ``WEBP_USE_SSE2`` / ``WEBP_USE_SSE41``,转而引用上游
    未收录的 ``VP8DspInitSSE2`` / ``WebPInitAlphaProcessingSSE2`` 等符号,
    链接失败:

        Undefined symbols for architecture x86_64:
          "_VP8DspInitSSE2", referenced from: _VP8DspInit in webp_dec.o
          ...
        ld: symbol(s) not found for architecture x86_64

    这与 macOS 版本无关(部署目标 26.0 也一样炸),只影响 x86_64 架构。

修法
    libwebp 内部**没有任何文件直接用** ``__SSE*__`` 宏,全部经由
    ``src/dsp/cpu.h`` 间接判定。所以两处改动即可:

    1. ``src/dsp/cpu.h``:在 ``WEBP_USE_SSE2`` / ``WEBP_USE_SSE41`` 两个判定
       里加 ``WEBP_DISABLE_X86_SIMD`` 守卫;
    2. ``project.pbxproj``:给每个 libwebp 源文件加
       ``-DWEBP_DISABLE_X86_SIMD=1``。pbxproj 用
       ``PBXFileSystemSynchronizedBuildFileExceptionSet`` 按相对路径给每个
       文件加编译标志(上游给 libwebp 的是 ``-Os -w``),这是现成的注入点。

    NEON 的判定(``__ARM_NEON__`` / ``__aarch64__``)与 SSE 完全独立,所以
    arm64 的 SIMD 优化不受影响;x86_64 改走纯 C 实现(功能一致,少了加速)。

用法
    python3 assets/fix-libwebp-x86.py <仓库根目录>
    幂等:重复执行不会重复改写。
"""

import os
import re
import sys

LIBWEBP_X86_SIMD_FLAG = "-DWEBP_DISABLE_X86_SIMD=1"

# cpu.h 里两处 SIMD 判定块的原文(用于精确替换)。
LIBWEBP_CPU_H_SSE_BLOCKS = (
    ("#if (defined(__SSE2__) || defined(WEBP_MSC_SSE2)) && \\\n"
     "    (!defined(HAVE_CONFIG_H) || defined(WEBP_HAVE_SSE2))\n"
     "#define WEBP_USE_SSE2"),
    ("#if (defined(__SSE4_1__) || defined(WEBP_MSC_SSE41)) && \\\n"
     "    (!defined(HAVE_CONFIG_H) || defined(WEBP_HAVE_SSE41))\n"
     "#define WEBP_USE_SSE41"),
)


def patch_cpu_h(path):
    """在 cpu.h 的两处 SSE 判定里加守卫。返回是否改动。"""
    if not os.path.isfile(path):
        return False
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    original = text
    for block in LIBWEBP_CPU_H_SSE_BLOCKS:
        if block not in text:
            continue
        # 守卫必须接在判定表达式里(第二行末尾);另起一行会变成独立语句,
        # 报 "expected identifier or '('"。
        lines = block.split("\n")
        if len(lines) < 3:
            continue
        lines[1] = lines[1] + " && \\\n    !defined(WEBP_DISABLE_X86_SIMD)"
        text = text.replace(block, "\n".join(lines))
    if text == original:
        return False
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return True


def patch_pbxproj(path):
    """给每个 libwebp 源文件的逐文件编译标志加上 x86 SIMD 开关。"""
    if not os.path.isfile(path):
        return 0
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    original = text

    def fix(m):
        path_, flags = m.group(1), m.group(2)
        if "libwebp" not in path_ or LIBWEBP_X86_SIMD_FLAG in flags:
            return m.group(0)
        return '"{}" = "{} {}";'.format(path_, flags, LIBWEBP_X86_SIMD_FLAG)

    text = re.sub(r'"(ThirdParty/libwebp/[^"]+\.c)" = "([^"]*)";', fix, text)
    if text == original:
        return 0
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return text.count(LIBWEBP_X86_SIMD_FLAG)


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    cpu_h = os.path.join(root, "Compositor", "ThirdParty", "libwebp", "src", "dsp", "cpu.h")
    pbx = os.path.join(root, "Compositor.xcodeproj", "project.pbxproj")
    changed = patch_cpu_h(cpu_h)
    count = patch_pbxproj(pbx)
    if changed or count:
        print("fix-libwebp-x86: cpu.h 守卫={} pbxproj 条目={}".format(1 if changed else 0, count))
    else:
        print("fix-libwebp-x86: 无需改动")


if __name__ == "__main__":
    main()
