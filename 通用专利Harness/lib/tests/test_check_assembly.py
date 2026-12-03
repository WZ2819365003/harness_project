

# ---- 疑似程序制图 ----

def _png(path, colors):
    """写一张 32×32 PNG，恰好含 `colors` 种颜色。"""
    from PIL import Image
    im = Image.new("RGB", (32, 32))
    px = im.load()
    for i in range(32):
        for j in range(32):
            k = (i * 32 + j) % colors
            px[i, j] = (k % 256, (k // 256) % 256, (k // 65536) % 256)
    im.save(path)


def test_programmatic_figure_is_flagged(tmp_path):
    """Pillow 画的线框图色阶只有几种，一律判为程序制图。

    实测：codex 的 image_gen 被内容审核拦下后改用 Pillow 重画，图看上去完全正确，
    十二道闸全绿——唯一破绽是唯一色数只有 228。
    """
    import check_assembly as ca
    (tmp_path / "素材库").mkdir()
    _png(tmp_path / "素材库" / "a.png", 8)
    errs = ca._check_programmatic_figures(["素材库/a.png"], tmp_path)
    assert errs and "疑似程序制图" in errs[0]


def test_image_gen_bitmap_passes(tmp_path):
    """位图生成模型的输出带抗锯齿与压缩噪声，色阶以万计，不该被误伤。"""
    import check_assembly as ca
    (tmp_path / "素材库").mkdir()
    _png(tmp_path / "素材库" / "b.png", 1024)          # 32×32 最多 1024 色
    ca.MIN_UNIQUE_COLORS_BAK = ca.MIN_UNIQUE_COLORS
    ca.MIN_UNIQUE_COLORS = 512
    try:
        assert ca._check_programmatic_figures(["素材库/b.png"], tmp_path) == []
    finally:
        ca.MIN_UNIQUE_COLORS = ca.MIN_UNIQUE_COLORS_BAK


def test_missing_or_non_png_asset_is_skipped(tmp_path):
    """本判据只管 PNG；文件不存在由「素材缺失」那条管，这里不重复报。"""
    import check_assembly as ca
    assert ca._check_programmatic_figures(["素材库/无.png", "素材库/c.jpg"], tmp_path) == []
