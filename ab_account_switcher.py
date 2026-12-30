import time
from base_plugin import BasePlugin, MethodHook
from hook_utils import find_class, get_method, get_field
from android_utils import run_on_ui_thread

__id__ = "ab_account_switcher"
__name__ = "ActionBar Account Switcher"
__description__ = "Свайп влево/вправо по заголовку на главном экране переключает аккаунты с анимацией"
__author__ = "AI Assistant"
__version__ = "1.0.0"
__app_version__ = ">=12.5.1"


class ActionBarTouchHook(MethodHook):
    def __init__(self, plugin):
        self.plugin = plugin
        self.start_x = 0.0
        self.start_y = 0.0
        self.is_swiping = False
        self.last_switch_time = 0.0

    def before_hooked_method(self, param):
        action_bar = param.thisObject
        event = param.args[0]

        # Проверяем, что это ActionBar главного экрана (DialogsActivity)
        parent_fragment = get_field(action_bar, "parentFragment")
        if parent_fragment is None or parent_fragment.getClass().getName() != "org.telegram.ui.DialogsActivity":
            return

        action = event.getActionMasked()
        x = event.getRawX()
        y = event.getRawY()

        # 0 = ACTION_DOWN
        if action == 0:
            self.start_x = x
            self.start_y = y
            self.is_swiping = False

        # 2 = ACTION_MOVE
        elif action == 2:
            dx = x - self.start_x
            dy = y - self.start_y

            # Начинаем отслеживать горизонтальный свайп, если смещение > 35px
            if not self.is_swiping and abs(dx) > 35 and abs(dx) > abs(dy) * 1.5:
                self.is_swiping = True

            if self.is_swiping:
                title_view = self.plugin.get_title_view(action_bar)
                if title_view is not None:
                    # Плавное следование текста за пальцем с небольшим сопротивлением
                    title_view.setTranslationX(dx * 0.45)
                    alpha = max(0.25, 1.0 - abs(dx) / 450.0)
                    title_view.setAlpha(alpha)
                param.setResult(True)

        # 1 = ACTION_UP, 3 = ACTION_CANCEL
        elif action in (1, 3):
            if self.is_swiping:
                dx = x - self.start_x
                title_view = self.plugin.get_title_view(action_bar)
                threshold = 130.0  # Порог срабатывания свайпа в пикселях

                now = time.time()
                if action == 1 and abs(dx) > threshold and (now - self.last_switch_time) > 0.6:
                    self.last_switch_time = now
                    # Свайп влево (dx < 0) -> следующий аккаунт (+1), вправо (dx > 0) -> предыдущий (-1)
                    direction = 1 if dx < 0 else -1
                    self.plugin.animate_and_switch(action_bar, title_view, direction)
                else:
                    # Возврат текста на место, если свайп был коротким
                    if title_view is not None:
                        title_view.animate().translationX(0.0).alpha(1.0).setDuration(180).start()

                self.is_swiping = False
                param.setResult(True)


class AccountSwitcherPlugin(BasePlugin):
    def on_plugin_load(self):
        self.unhook_touch = None
        self.unhook_intercept = None

        ActionBar = find_class("org.telegram.ui.ActionBar.ActionBar")
        MotionEvent = find_class("android.view.MotionEvent")

        if ActionBar and MotionEvent:
            hook = ActionBarTouchHook(self)
            on_touch = get_method(ActionBar, "onTouchEvent", MotionEvent)
            on_intercept = get_method(ActionBar, "onInterceptTouchEvent", MotionEvent)

            if on_touch:
                self.unhook_touch = self.hook_method(on_touch, hook)
            if on_intercept:
                self.unhook_intercept = self.hook_method(on_intercept, hook)

    def on_plugin_unload(self):
        if self.unhook_touch:
            self.unhook_touch.unhook()
        if self.unhook_intercept:
            self.unhook_intercept.unhook()

    def get_title_view(self, action_bar):
        # В exteraGram/Telegram заголовок может быть в titleTextView[0] или titleTextView
        tv = get_field(action_bar, "titleTextView")
        if tv is None:
            return None
        try:
            # Если это массив SimpleTextView[]
            return tv[0]
        except Exception:
            return tv

    def get_active_accounts(self):
        UserConfig = find_class("org.telegram.messenger.UserConfig")
        max_accounts = get_field(UserConfig, "MAX_ACCOUNT_COUNT") or 4
        active = []
        for i in range(max_accounts):
            cfg = UserConfig.getInstance(i)
            if cfg is not None and cfg.isClientActivated():
                active.append(i)
        return active

    def animate_and_switch(self, action_bar, title_view, direction):
        UserConfig = find_class("org.telegram.messenger.UserConfig")
        current_acc = get_field(UserConfig, "selectedAccount")
        active_accounts = self.get_active_accounts()

        if len(active_accounts) <= 1:
            if title_view is not None:
                title_view.animate().translationX(0.0).alpha(1.0).setDuration(180).start()
            return

        try:
            curr_idx = active_accounts.index(current_acc)
        except ValueError:
            curr_idx = 0

        next_idx = (curr_idx + direction) % len(active_accounts)
        target_account = active_accounts[next_idx]

        # Анимация улета старого ника в сторону свайпа
        out_x = -220.0 if direction > 0 else 220.0
        if title_view is not None:
            title_view.animate().translationX(out_x).alpha(0.0).setDuration(130).start()

        # Задержка для завершения анимации улета и вызов нативного переключения
        def perform_switch():
            context = action_bar.getContext()
            if context is not None and hasattr(context, "switchToAccount"):
                context.switchToAccount(target_account, True)

        action_bar.postDelayed(run_on_ui_thread(perform_switch), 120)
