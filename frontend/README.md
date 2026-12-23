# Warehouse 3PL mobile app

The app for floor staff: receive, put away, pick, pack and ship. The same source makes the web app at `/wms` and the Android app. The server side is `warehouse_3pl/api/mobile.py`.

| Command | Result |
|---|---|
| `npm install` | Needed once |
| `npm test` | Unit tests |
| `npm run build` | Web app in `warehouse_3pl/public/mobile` and `warehouse_3pl/www/wms.html`. Commit both: the server does not run Node. |
| `npm run build:android`, then `cd android && ./gradlew assembleDebug` | Debug APK in `android/app/build/outputs/apk/debug`. Needs JDK 17 and the Android SDK. |

Raise `version` in `package.json` for every release. The Android version code comes from it.

To test the Android app against a local site, run `adb reverse tcp:8000 tcp:8000` and enter `http://localhost:8000` in the app. Only debug builds accept this address.
