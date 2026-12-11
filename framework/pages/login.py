from .base import BasePage


class LoginPage(BasePage):
    path = "/login"

    def __init__(self, page):
        super().__init__(page)
        self.email = page.get_by_label("Email")
        self.password = page.get_by_label("Password")
        self.submit = page.get_by_role("button", name="Log in")
        self.error = page.locator("#login-error")

    def log_in(self, email: str, password: str):
        self.email.fill(email)
        self.password.fill(password)
        self.submit.click()
        return self


class RegisterPage(BasePage):
    path = "/register"

    def __init__(self, page):
        super().__init__(page)
        self.name = page.get_by_label("Name")
        self.email = page.get_by_label("Email")
        self.password = page.get_by_label("Password")
        self.submit = page.get_by_role("button", name="Create account")
        self.error = page.locator("#register-error")

    def register(self, name: str, email: str, password: str):
        self.name.fill(name)
        self.email.fill(email)
        self.password.fill(password)
        self.submit.click()
        return self
