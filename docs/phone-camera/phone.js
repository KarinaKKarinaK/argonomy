(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const LK = window.LivekitClient;
  const invite = new URLSearchParams(location.hash.slice(1));
  const serverUrl = invite.get("url");
  const token = invite.get("token");
  // A URL fragment is not sent to the host, and removing it avoids accidental sharing.
  if (location.hash) history.replaceState(null, "", location.pathname + location.search);

  let room = null, track = null, wakeLock = null, statsTimer = null, busy = false;
  const status = (message) => { $("status").textContent = message; };
  const validServer = (() => { try { return new URL(serverUrl).protocol === "wss:"; } catch { return false; } })();
  if (!LK) status("LiveKit SDK did not load. Check your connection and reload the invite.");
  else if (!validServer || !token) status("No valid camera invite. Open the private link or scan the QR code from Loops Studio.");
  else { status("Ready. Tap Start streaming and allow camera access."); $("start").disabled = false; }

  async function stop(message = "Stopped.") {
    if (statsTimer) clearInterval(statsTimer);
    statsTimer = null;
    if (wakeLock) await wakeLock.release().catch(() => {});
    wakeLock = null;
    const oldRoom = room, oldTrack = track;
    room = null; track = null;
    if (oldTrack) { oldTrack.detach($("preview")); oldTrack.stop(); }
    if (oldRoom) await oldRoom.disconnect().catch(() => {});
    $("preview").srcObject = null;
    $("stats").textContent = "";
    $("start").disabled = !validServer || !token || !LK;
    $("stop").disabled = true;
    $("facing").disabled = false;
    $("size").disabled = false;
    status(message);
  }

  async function showStats() {
    if (!track) return;
    try {
      const stats = (await track.getSenderStats())[0];
      if (!stats) return;
      const fps = Math.round(stats.framesPerSecond || 0);
      const rtt = stats.roundTripTime == null ? "—" : `${Math.round(stats.roundTripTime * 1000)} ms`;
      $("stats").textContent = `${fps} fps sent · ${stats.frameWidth || "?"} × ${stats.frameHeight || "?"} · network RTT ${rtt}`;
    } catch { /* Browser stats support varies. The stream continues. */ }
  }

  $("start").addEventListener("click", async () => {
    if (busy || room || !LK || !validServer || !token) return;
    busy = true;
    $("start").disabled = true;
    $("facing").disabled = true;
    $("size").disabled = true;
    try {
      const [width, height] = $("size").value.split("x").map(Number);
      status("Opening phone camera…");
      track = await LK.createLocalVideoTrack({
        facingMode: $("facing").value,
        resolution: {width, height, frameRate: 30},
      });
      track.attach($("preview"));
      await $("preview").play().catch(() => {});
      room = new LK.Room();
      room.on(LK.RoomEvent.Disconnected, () => { if (!busy && room) void stop("Connection ended. Tap Start streaming to reconnect."); });
      status("Connecting to LiveKit…");
      await room.connect(serverUrl, token, {autoSubscribe: false});
      await room.localParticipant.publishTrack(track, {
        source: LK.Track.Source.Camera,
        simulcast: false,
        degradationPreference: "maintain-framerate",
        videoEncoding: {maxBitrate: width <= 640 ? 900_000 : 1_500_000, maxFramerate: 30},
      });
      $("stop").disabled = false;
      status("Live. Keep this page visible and your phone unlocked.");
      if (navigator.wakeLock) wakeLock = await navigator.wakeLock.request("screen").catch(() => null);
      statsTimer = setInterval(showStats, 1000);
      void showStats();
    } catch (error) {
      await stop(`Could not start: ${error.message || error}`);
    } finally { busy = false; }
  });
  $("stop").addEventListener("click", () => { if (!busy) void stop(); });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && room) status("Keep this page visible to maintain the camera stream.");
    else if (room) status("Live. Keep this page visible and your phone unlocked.");
  });
})();
