document.getElementById("enter-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = document.getElementById("msg");
  let r;
  try {
    r = await fetch("/enter", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ token: document.getElementById("token").value }),
    });
  } catch {
    msg.textContent = "연결하지 못했습니다(연결 확인)";
    return;
  }
  if (r.ok) location.href = "/";
  else {
    const d = (await r.json().catch(() => ({}))).detail;  // 너무 긴 토큰은 검사 실패(422)의 목록으로 온다
    msg.textContent = Array.isArray(d) ? "토큰이 틀립니다" : d || `오류 ${r.status}`;
  }
});
