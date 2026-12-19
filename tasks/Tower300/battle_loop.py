class BattleLoop:
    def __init__(self, rounds=0):
        if rounds < 0:
            raise ValueError('局数不能为负数')
        self.rounds = rounds
        self.completed = 0
        self.started = False
        self.settling = False
        self.resume_needs_settlement = False
        self.last_action = float('-inf')
        self.reset_observation()

    def reset_observation(self):
        """Discard stale UI evidence without losing an in-flight challenge."""
        self.previous = None
        self.stable = 0

    def after_pause(self):
        self.reset_observation()
        # If the player dismissed an unseen result manually, the ready screen
        # cannot prove whether the previously issued challenge settled.
        self.resume_needs_settlement |= self.started

    @property
    def settlement_missing(self):
        return self.resume_needs_settlement and self.previous == 'challenge' and self.stable >= 2

    def step(self, challenge, ended, now):
        observed = ('challenge' if challenge is not None else
                    'summary' if isinstance(ended, tuple) else 'ended' if ended else None)
        self.stable = self.stable + 1 if observed == self.previous else 1
        self.previous = observed
        if observed is None or self.stable < 2:
            return None
        if observed in ('ended', 'summary'):
            if not self.settling:
                if self.started:
                    self.completed += 1
                self.started = False
                self.resume_needs_settlement = False
                self.settling = True
            if now - self.last_action >= 1.5:
                if isinstance(ended, tuple):
                    return 'close_summary', ended
                return 'continue', (640, 680)
        elif self.resume_needs_settlement:
            return None
        elif self.rounds and self.completed >= self.rounds:
            return 'stop', None
        elif now - self.last_action >= 4:
            return 'challenge', challenge
        return None

    def confirm_action(self, action, now):
        self.last_action = now
        if action == 'challenge':
            self.settling = False
            self.started = True
