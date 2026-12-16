import json
from pathlib import Path
from module.config.atomicwrites import atomic_write


class Addition:
    @staticmethod
    def _local_labels(locale):
        path = Path.cwd() / 'assets' / 'i18n' / f'{locale}.json'
        if not path.is_file():
            return {}
        return json.loads(path.read_text(encoding='utf-8'))

    @classmethod
    def load_additions(cls) -> dict:
        return {locale: cls._local_labels(locale) for locale in ('en-US', 'zh-CN')}


class I18n(Addition):
    file_zh_cn = Path.cwd() / 'module' / 'config' / 'i18n' / 'zh-CN.json'

    @classmethod
    def trans_zh_cn(cls, text) -> str:
        cn_zh_data = cls.load_zh_cn()
        return cn_zh_data[text] if text in cn_zh_data else text

    @classmethod
    def save_zh_cn(cls, data) -> None:
        cls.file_zh_cn.parent.mkdir(parents=True, exist_ok=True)
        labels = {**cls._local_labels('zh-CN'), **data}
        with atomic_write(cls.file_zh_cn, overwrite=True, encoding='utf-8') as f:
            json.dump(labels, f, indent=2, ensure_ascii=False, default=str)

    @classmethod
    def load_zh_cn(cls) -> dict:
        labels = cls._local_labels('zh-CN')
        if cls.file_zh_cn.is_file():
            labels.update(json.loads(cls.file_zh_cn.read_text(encoding='utf-8')))
        return labels


if __name__ == '__main__':
    print(I18n.load_zh_cn())
