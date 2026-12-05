# AB-CD
A short multiplayer fighting game with rollback netcode.

## Playing online
Players never connect to each other. Both connect to a dedicated server, which pairs them into
a match and relays their input:

```
client <-> server <-> client
```

The server is a small Python program and does not need Godot. Start it from the `ab-cd` folder:

```
python -m net.dedicated_server
```

It listens on UDP port 7777; `--port`, `--bind` and `--max-peers` change the defaults. Leave it
running, then press Start game in two copies of the game.

The game looks for the server on its own machine. To play across machines, set `server_address`
(and `server_port`, if you changed it) on the `Main menu` node of `Assets/main_menu.tscn` to
where the server runs. That machine's firewall has to let the UDP port in.
