# Changes

The top section is shown in the app when it offers an update.

## 1.5.2

- The "paused" notification also comes when nobody has joined since the server started. Before, it only came after someone had played
- The phone app looks for updates each time you come back to it, not only when it starts. The Laptop page has a button to look now, and says when that failed

## 1.5.1

- Notifications on the PC, also when the app is closed: a server paused, went to sleep or woke up, the laptop's battery is low, its charger was unplugged or plugged in. Turn them on once on the new Notifications page
- When Tailscale SSH on the laptop waits for your approval, the app shows its link. Before, the sign-in stopped with "did not finish it in time"
- The phone app can tell you when the charger is plugged in again. That also clears the battery warnings
- When Google does not register the phone for notifications, the app tries again by itself and then says the real reason
- When a sign-in fails, Details says where it stopped and what the laptop said
- The battery's time left also works on laptops that do not say how much power they use. The app measures how fast the charge drops and remembers it

## 1.5.0

- Server Panel for Android: the same servers, players, chat, console, plugins, files and terminal, laid out for a phone
- The phone app can notify you, also when it is closed: a server paused, went to sleep or woke up, the laptop's battery is low, or its charger was unplugged. Set it up once on the Laptop page
- The phone app signs in by itself when you saved the password, and tells you when Tailscale is off
- The phone app updates itself from here too. Android asks you to confirm

## 1.4.0

- CPU, RAM, disk, battery and temperature are green, amber or red, depending on how high the load is or how low the battery is
- The laptop's battery now shows whether it is charging, about how long it lasts at the current use, and when it will be full
- Point at a bundle or shulker box in an inventory to see pictures of everything inside. Click it to open it, also when it is inside another one
- Bundles on servers older than 1.20.5 show what is inside
- Leaving and coming back within a minute counts as one session in the playtime chart
- Stop a server later: in the Stop menu choose when, from 1 minute to 2 hours. Players are warned in the game chat right away and again as the time runs out, the last time 10 seconds before
- The warnings come in each player's game language when the sleep watcher knows it, otherwise in Ukrainian and English
- The time left is shown on the server, and Cancel stop calls it off. The countdown goes on when the app is closed
- Base plugins: keep a set of plugins you want everywhere, and add it to a server of any Minecraft version. Find it on the Servers page, or tick it when you create a server
- Copy plugins from one server to another with Copy plugins on the Plugins tab. The app finds the version of each plugin that fits and shows it before anything is changed
- You can copy the plugins' settings too, while the other server is stopped. Settings that are already there stay

## 1.3.0

- A player's inventory now looks like the game's: slots with the real item pictures, counts and wear, the hotbar, armor and off hand, and the player wearing the armor
- Point at an item to see its enchantments, durability and what is inside a shulker box or bundle
- The pictures come from Mojang. The first time you open an inventory, the app downloads about 41 MB and keeps 3 MB on your PC

## 1.2.0

- New Players tab on every server: where each player is, with a map of the world around them. It refreshes every minute or when you choose Refresh
- The map also works underground, in the Nether and in worlds made by plugins. Point at it to see the block and its coordinates
- See a player's inventory, health, food and level
- The map shows the world as the game last saved it. Save world and refresh brings it up to date

## 1.1.0

- The seed search is now inside the New server and Reset world menus, under the seed field. Choose Use on a seed to fill it in
- The separate Seeds page is gone

## 1.0.0

- The app tells you when a new version is out and updates itself with one click
