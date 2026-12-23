document.getElementById("enter-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = document.getElementById("msg");
  const r = await fetch("/enter", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ token: document.getElementById("token").value }),
  });
  if (r.ok) location.href = "/";
  else msg.textContent = (await r.json().catch(() => ({}))).detail || `오류 ${r.status}`;
});
