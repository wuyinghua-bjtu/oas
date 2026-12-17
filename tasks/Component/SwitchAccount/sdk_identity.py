"""Resolve SDK rows against the current roster before confirming a selection."""


_PUNCTUATION = str.maketrans({'＠': '@', '．': '.', '。': '.', '…': '...', '⋯': '...'})


def _text(value):
    return ''.join(value.split()).translate(_PUNCTUATION) if isinstance(value, str) else ''


def _mailbox(text):
    name, _, domain = _text(text).partition('@')
    return name, domain.casefold()


def clipped_domain(text):
    """The SDK draws an ellipsis. OCR can leave one or more of its dots."""
    name, domain = _mailbox(text)
    return bool(name and domain.endswith('.') and '@' not in domain)


def _matches_clip(identity, text):
    user, provider = _mailbox(identity)
    name, suffix = _mailbox(text)
    visible = suffix.rstrip('.')
    return (bool(user and provider) and user == name and suffix != visible
            and len(visible) >= 2 and '..' not in visible
            and provider.startswith(visible))


def _clip_for(account, text):
    return any(_matches_clip(value, text)
               for value in (account.account, *account.account_alias.split('#')) if value)


class SdkIdentity:
    def __init__(self, account, roster=()):
        self.account = account
        target = _mailbox(account.account)
        # Several characters may share one login. Keep different alias sets
        # for that login, but never count its characters as competing logins.
        self.has_roster = bool(roster)
        self.peers = tuple({(p.account, p.account_alias): p for p in (roster or ())
                            if p.account and _mailbox(p.account) != target}.values())

    def direct(self, text):
        """Clipped rows must go through selection verification before submission."""
        if clipped_domain(text) or not self.account.is_account_alias(text):
            return False
        return not any(peer.is_account_alias(text) for peer in self.peers)

    def _unique_clip(self, text):
        if not self.account.account or not _clip_for(self.account, text):
            return False
        return not any(_clip_for(peer, text) or peer.is_account_alias(text) for peer in self.peers)

    def candidate(self, text):
        """A list click only selects the row. It does not authorize login."""
        if not self.has_roster:
            return self.account.is_account_alias(text)
        # In the list OCR can read the letter o as 0 in the final domain
        # label. Keep digits in the username and provider untouched. The
        # selected row must independently pass the strict checks below.
        user, domain = _mailbox(text)
        provider, _, tld = domain.rpartition('.')
        if user and provider and tld.count('0') == 1:
            letters = tld.replace('0', 'o')
            if letters.isascii() and letters.isalpha():
                corrected = user + '@' + provider + '.' + letters
                if any(p.is_account_alias(text) or p.is_account_alias(corrected) for p in self.peers):
                    return False
                return self.direct(text) or self.direct(corrected)
        return self.direct(text) or self._unique_clip(text)

    def selected(self, cropped, rows):
        """Cross-check the small crop and the complete selected row on one frame."""
        if len(rows) != 1:
            return False
        full = rows[0].ocr_text
        if self.direct(full):
            if clipped_domain(cropped):
                return self._unique_clip(cropped)
            return self.direct(cropped) or self._missing_initial(cropped, full)
        if not self._unique_clip(full):
            return False
        return self._unique_clip(cropped) or self._missing_initial(cropped, full)

    def _missing_initial(self, cropped, full):
        # The narrow crop sometimes loses the leading letter before a long
        # number. Only the wide crop may supply it, never infer it from config.
        user, domain = _mailbox(full)
        short, short_domain = _mailbox(cropped)
        return (len(user) > 7 and user[0].isalpha() and short.isdigit() and user[1:] == short
                and bool(short_domain.rstrip('.')) and domain.rstrip('.') == short_domain.rstrip('.')
                and not any(_mailbox(other)[0] == short for p in self.peers
                            for other in (p.account, *p.account_alias.split('#'))))
