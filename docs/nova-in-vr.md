# Nova in VR (Meta Quest 3)

See Nova (or Makima, or Lucy - whoever is chosen in ⚙) standing life-size in your room through the Quest's
passthrough, and talk to her. Nothing is installed on the headset: it is a web page in the Quest's own browser.

## One-time setup (about 3 minutes)

1. **Same Wi-Fi.** Put the laptop and the Quest on the same home Wi-Fi.
2. **Switch it on.** In Nova on the laptop: ⚙ → **📱 Phone** tab → **🥽 Nova in VR** (at the bottom) → tick *Switch on Nova in VR*.
   It shows an address like `https://192.168.1.23:5058/vr`.
   - If Windows asks *"Allow Python on networks?"*, tick **Private networks** and press **Allow**. (Without it the
     headset can't reach the laptop.)
3. **Get a pairing code.** Press **New pairing code**. Six digits appear (they work for 10 minutes).
4. **Open the page on the Quest.** Put on the headset, open the **Browser**, and type the address from step 2
   exactly, including `https://` and `:5058`.
5. **Accept the warning (first time only).** The browser says the connection isn't private - that's because the
   laptop made its own certificate. Tap **Advanced** → **Proceed to 192.168.… (unsafe)**. This is your own laptop.
6. **Pair.** Type the six digits and press **Pair**. The headset remembers it; you won't need a code again.
7. **Allow the microphone** when the browser asks (it asks when you press the button in the next step).

## Every time

1. Open the page (it's in the browser's history / add it as a bookmark).
2. Press **See her in my room** (mixed reality) - or **Enter VR** for a dark room instead of your own.
3. She appears on the floor about 1.5 m in front of you, facing you.
   - **Hold the trigger** (either controller, or pinch with your hand) while you talk, let go when done.
     Her answer appears above her head and she says it out loud, lips moving.
   - **Squeeze the grip button** to bring her back in front of you if you walked away.
   - Press the **Meta button** to leave.

When she wants to do something on the laptop that changes things, she asks first - just say **"yes"** or **"no"**.

## If something goes wrong

| What you see | What to do |
|---|---|
| The page doesn't open / takes forever | Laptop and Quest on the same Wi-Fi? Nova running? Did you press *Allow* on the Windows firewall question? (If you missed it: Windows Security → Firewall → *Allow an app through firewall* → tick *Python* for Private.) |
| The address in ⚙ changed | Your router gave the laptop a new address: use the new one and accept the warning once more. |
| "Not paired" / asks for a code again | Press *New pairing code* in ⚙ and type it in. |
| No *See her in my room* button | You opened `http://` instead of `https://`, or another browser. Use the Quest's own Browser. |
| "Sorry, I didn't catch that" | Hold the trigger the whole time you speak, and talk a bit closer/louder. |
| She speaks in a robot voice | The laptop's natural voice (Kokoro) isn't installed; the headset's own voice is used instead. |

## How it works (for the curious)

- The headset draws everything itself (three.js + three-vrm, WebXR); the laptop's graphics card isn't used for VR.
  The laptop only writes down what you said (Whisper, on the laptop) and makes her voice (Kokoro, on the laptop).
- The page is `static/mobile/vr.html`, served by the iPhone app's server (`nova/core/mobile.py`) with the same
  pairing and the same Yes / No rule. The Quest reaches it through an extra HTTPS listener on port 5058
  (`nova/core/vr.py`) that only answers devices on your home network and only while the switch is on.
- WebXR and the microphone only work on secure (`https://`) pages, hence the self-signed certificate. It is made with
  Windows' own .NET and kept in Nova's data folder (`vr-cert.pem`, `vr-key.pem`).
- She stands with a simple idle (breathing, blinking, looking at you, lip movement from her voice). Her full set of
  desktop moves (dances, waves, …) isn't in VR yet.

**Advanced alternative (no Wi-Fi, no warning):** with the Quest in developer mode and connected by USB,
`adb reverse tcp:5057 tcp:5057` makes `http://localhost:5057/vr` work in the headset (with the iPhone app switched on).
