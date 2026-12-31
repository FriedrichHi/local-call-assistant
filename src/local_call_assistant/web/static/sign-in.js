"use strict";

const message = document.getElementById("message");

async function signIn(answer) {
  const response = await fetch("/api/sign-in", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(answer),
  });
  if (response.ok) {
    location.replace("/");
    return;
  }
  const refusal = await response.json().catch(() => ({}));
  message.textContent = refusal.error || "Signing in did not work. Try again.";
}

document.getElementById("sign-in").addEventListener("submit", (event) => {
  event.preventDefault();
  message.textContent = "";
  signIn({ key: document.getElementById("key").value.trim() }).catch(() => {
    message.textContent = "The page is not running, or this device is offline.";
  });
});

// The app opens its window or your chosen browser with a code that works once. It is in the part of
// the address that browsers do not send, and is removed from it right away.
const code = location.hash.slice(1);
if (code) {
  history.replaceState(null, "", location.pathname);
  signIn({ code }).then(() => {
    if (message.textContent) message.textContent = "This link was already used. Enter the page key.";
  }).catch(() => {});
}
