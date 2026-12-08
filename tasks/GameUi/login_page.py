from module.atom.ocr import RuleOcr


def current_login_page_visible(image):
    entry = (500, 530, 280, 130)
    sidebar = (1170, 100, 110, 380)
    entry_reader = RuleOcr(roi=entry, area=entry, mode='Full', method='Default',
                           keyword='', name='current_login_entry')
    entries = [''.join(str(row.ocr_text).split())
               for row in entry_reader.detect_and_ocr(image)]
    # SDK frames sometimes drop the last glyph (进入戏) or split the label.
    if not any('进入' in text and ('游戏' in text or '戏' in text) for text in entries):
        return False
    sidebar_reader = RuleOcr(roi=sidebar, area=sidebar, mode='Full', method='Default',
                             keyword='', name='current_login_sidebar')
    labels = ''.join(''.join(str(row.ocr_text).split())
                     for row in sidebar_reader.detect_and_ocr(image))
    # Observed OCR variant: 用户中心 may be read as 用启中心.
    return '中心' in labels and ('账号' in labels or ('扫码' in labels and '反馈' in labels))
