from pydantic import Field, BaseModel
import re

from tasks.Component.config_base import DateTime


class AccountInfo(BaseModel):
    """
        character:   角色名字
        svr:         角色所在服务器
        account:     账号
        appleOrAndroid:  角色所属平台 安卓/苹果(可选)
                False           Apple
                True            Android
    """
    character: str = Field(default="", description='character_help')
    svr: str = Field(default="", description="svr_help")
    account: str = Field(default="", description="account_help")
    # 为防止ocr出错 暂定格式 字符串以#分割
    account_alias: str = Field(default="", description="account_alias_help")
    apple_or_android: bool = Field(default=True, description="apple_or_android_help")
    # 上一次执行成功的时间 ,防止出错时重复登录浪费时间
    last_complete_time: DateTime = Field(default=DateTime.fromisoformat("2023-01-01 00:00:00"), description="last_complete_time_help")

    def is_account_alias(self, ocr_account):
        """Match one SDK account, including its known masked and banner forms."""
        if not isinstance(ocr_account, str) or not self.account.strip():
            return False
        text = ''.join(ocr_account.split()).replace('＠', '@').replace('＊', '*')
        text = re.sub(r'^(?:账号|帐号|当前账号|当前帐号)[:：]', '', text)
        text = re.split(r'[，,]?(?:上次登录|上次登陆|欢迎进入游戏|欢迎回来)', text, maxsplit=1)[0]
        if not text:
            return False
        masked = re.fullmatch(r'(\d{3})\*{1,6}(\d{4})', text)
        for identity in (self.account, *self.account_alias.split('#')):
            identity = ''.join(identity.split()).replace('＠', '@').replace('＊', '*')
            local, separator, domain = identity.partition('@')
            if not local or not local.strip('*'):
                continue
            if text == identity:
                return True
            if separator and domain and text.startswith(local + '@'):
                observed_domain = text[len(local)+1:].casefold()
                expected_domain = domain.casefold()
                if observed_domain == expected_domain:
                    return True
                if (expected_domain.endswith('.com')
                        and observed_domain in (expected_domain[:-1] + '...', expected_domain[:-1] + '…')):
                    return True
            if masked and re.fullmatch(r'\d{11}', local):
                if local[:3] == masked[1] and local[-4:] == masked[2]:
                    return True
            # Missing/misread @ is common. A visible different domain or an
            # extra digit is conflicting evidence, not a prefix match.
            if separator and domain and '@' not in text and text in (
                    local, local + domain, local + 'O' + domain, local + 'o' + domain):
                return True
        return False

    @staticmethod
    def preprocessAccount(account: str):
        """
            预处理账号信息 便于比对
            邮箱账号        去除@后面的部分 防止@被识别为其他
        @param account:
        @type account:
        @return:
        @rtype:
        """
        return account.split('@')[0]

    def is_valid(self):
        return self.character!="" and self.character is not None