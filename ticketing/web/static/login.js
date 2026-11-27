(function () {
  const tabs = Array.from(document.querySelectorAll(".tabs button"));
  const loginForm = document.getElementById("login-form");
  const registerForm = document.getElementById("register-form");
  const message = document.getElementById("auth-message");

  function showMessage(text, ok = false) {
    message.textContent = text;
    message.classList.toggle("hidden", !text);
    message.classList.toggle("ok", ok);
  }

  function switchTab(name) {
    tabs.forEach((tab) => tab.classList.toggle("active", tab.dataset.tab === name));
    loginForm.classList.toggle("hidden", name !== "login");
    registerForm.classList.toggle("hidden", name !== "register");
    showMessage("");
  }

  tabs.forEach((tab) => tab.addEventListener("click", () => switchTab(tab.dataset.tab)));

  App.onSubmit(loginForm, async (data) => {
    try {
      await App.login(String(data.get("account")).trim(), String(data.get("password")));
      location.replace("/discover.html");
    } catch (error) {
      showMessage(error.message);
      throw error;
    }
  });

  App.onSubmit(registerForm, async (data) => {
    try {
      await App.api("/api/register", {
        method: "POST",
        body: {
          account: String(data.get("account")).trim(),
          display_name: String(data.get("display_name")).trim(),
          phone: String(data.get("phone")).trim(),
          password: String(data.get("password")),
        },
      });
      document.getElementById("login-account").value = String(data.get("account")).trim();
      switchTab("login");
      showMessage("注册成功，请登录。", true);
    } catch (error) {
      showMessage(error.message);
      throw error;
    }
  });

  if (App.hasToken()) {
    App.me()
      .then((data) => { if (data) location.replace("/discover.html"); })
      .catch(() => App.clearAuth());
  }
})();
