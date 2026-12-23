// 첫 그림 전에 메뉴 접기 상태를 <html class="mini">로, 어두운 화면을 <html data-theme="dark">로 붙인다(모듈은 그린 뒤 돌아 F5 때 펼친 메뉴 · 밝은 화면이 잠깐 보임).
// 키는 shell.js FOLD_KEY · THEME_KEY
try {
  if (localStorage.getItem("agent_dash_theme") === "dark") document.documentElement.dataset.theme = "dark";
  document.documentElement.classList.toggle("mini", localStorage.getItem("agent_dash_nav_mini") !== "0");
} catch {
  document.documentElement.classList.add("mini");
}
