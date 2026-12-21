
#!/usr/bin/env python3
# AssadNet Configuration Generator
# Designed & Developed by Assad - 2026

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

AS = {
    "isp-alpha": 65001,
    "isp-beta": 65002,
    "nablus": 65101,
    "ramallah": 65102,
    "jenin": 65103
}

RID = {
    "isp-alpha": "10.255.0.1",
    "isp-beta": "10.255.0.2",
    "nablus": "10.255.1.1",
    "ramallah": "10.255.2.1",
    "jenin": "10.255.3.1"
}

BRANCHES = ["nablus", "ramallah", "jenin"]

LINKS = [
    ("isp-alpha", "eth1", "nablus", "eth1", 1),
    ("isp-alpha", "eth2", "ramallah", "eth1", 2),
    ("isp-alpha", "eth3", "jenin", "eth1", 3),
    ("isp-beta", "eth1", "nablus", "eth2", 4),
    ("isp-beta", "eth2", "ramallah", "eth2", 5),
    ("isp-beta", "eth3", "jenin", "eth2", 6),
    ("isp-alpha", "eth4", "isp-beta", "eth4", 7)
]

peers = {r: {} for r in AS}
interfaces = {r: [] for r in AS}

for a, ai, b, bi, n in LINKS:
    ip1 = f"10.0.{n}.1"
    ip2 = f"10.0.{n}.2"

    interfaces[a].append((ai, ip1 + "/30"))
    interfaces[b].append((bi, ip2 + "/30"))

    peers[a][b] = (ip2, ai)
    peers[b][a] = (ip1, bi)


def static_route(router, destination, peer, distance):
    gateway, interface = peers[router][peer]

    return (
        f"ip route {RID[destination]}/32 "
        f"{gateway} {interface} {distance}"
    )


def static_config(router, backup):
    lines = []

    if router in BRANCHES:
        for dest in BRANCHES:
            if dest == router:
                continue

            lines.append(
                static_route(router, dest, "isp-alpha", 1)
            )

            if backup:
                lines.append(
                    static_route(router, dest, "isp-beta", 200)
                )

    else:
        other = (
            "isp-beta" if router == "isp-alpha"
            else "isp-alpha"
        )

        for dest in BRANCHES:
            lines.append(
                static_route(router, dest, dest, 1)
            )

            if backup:
                lines.append(
                    static_route(router, dest, other, 200)
                )

    return lines


def bgp_config(router):
    lines = []

    for i, branch in enumerate(BRANCHES, 1):
        lines.append(
            f"ip prefix-list LAB seq {i * 10} "
            f"permit {RID[branch]}/32"
        )

        lines.append(
            f"ip prefix-list P-{branch.upper()} "
            f"seq 10 permit {RID[branch]}/32"
        )

    if router in BRANCHES:
        for name, preference in [
            ("FROM-ALPHA", 200),
            ("FROM-BETA", 100)
        ]:
            lines.extend([
                f"route-map {name} permit 10",
                " match ip address prefix-list LAB",
                f" set local-preference {preference}",
                "exit",
                "!"
            ])

    lines.extend([
        f"router bgp {AS[router]}",
        f" bgp router-id {RID[router]}"
    ])

    for peer, (ip, _) in peers[router].items():
        lines.append(
            f" neighbor {ip} remote-as {AS[peer]}"
        )

    lines.append(" address-family ipv4 unicast")

    if router in BRANCHES:
        lines.append(f"  network {RID[router]}/32")

    for peer, (ip, _) in peers[router].items():
        lines.append(f"  neighbor {ip} activate")

        if router in BRANCHES:
            policy = (
                "FROM-ALPHA" if peer == "isp-alpha"
                else "FROM-BETA"
            )

            lines.append(
                f"  neighbor {ip} route-map {policy} in"
            )
            lines.append(
                f"  neighbor {ip} prefix-list "
                f"P-{router.upper()} out"
            )

        else:
            inbound = (
                f"P-{peer.upper()}"
                if peer in BRANCHES else "LAB"
            )

            lines.extend([
                f"  neighbor {ip} prefix-list {inbound} in",
                f"  neighbor {ip} prefix-list LAB out"
            ])

    lines.extend([
        " exit-address-family",
        "exit",
        "!"
    ])

    return lines


def generate(mode):
    config_dir = ROOT / "configs" / mode
    config_dir.mkdir(parents=True, exist_ok=True)

    topology_dir = ROOT / "topology"
    topology_dir.mkdir(exist_ok=True)

    daemon = "bgpd" if mode == "bgp" else "staticd"

    yaml = [
        f"name: assadnet-{mode}",
        "topology:",
        "  groups:",
        "    routers:",
        "      kind: frr",
        "      image: quay.io/frrouting/frr:containerlab-10.7.1",
        f"      daemons: [{daemon}]",
        "  nodes:"
    ]

    for router in AS:
        config = [
            "frr defaults traditional",
            f"hostname AssadNet-{router}",
            "log stdout",
            "!"
        ]

        if mode == "bgp":
            config += bgp_config(router)
        else:
            config += static_config(
                router, backup=(mode == "floating")
            )

        config.append("!")

        (config_dir / f"{router}.conf").write_text(
            "\n".join(config) + "\n"
        )

        yaml.extend([
            f"    {router}:",
            "      group: routers",
            f"      startup-config: ../configs/{mode}/{router}.conf",
            "      exec:",
            f"        - ip addr replace {RID[router]}/32 dev lo"
        ])

        for interface, ip in interfaces[router]:
            yaml.extend([
                f"        - ip link set {interface} up",
                f"        - ip addr replace {ip} dev {interface}"
            ])

    yaml.append("  links:")

    for a, ai, b, bi, _ in LINKS:
        yaml.append(
            f'    - endpoints: ["{a}:{ai}", "{b}:{bi}"]'
        )

    (topology_dir / f"{mode}.clab.yml").write_text(
        "\n".join(yaml) + "\n"
    )

    print(f"[SUCCESS] AssadNet {mode.upper()} generated")


print("=" * 50)
print("       ASSADNET CONFIGURATION ENGINE")
print("          Developed by Assad")
print("=" * 50)

for mode in ["static", "floating", "bgp"]:
    generate(mode)

print("=" * 50)
print("All network configurations generated.")

#!/usr/bin/env python3
# AssadNet Configuration Generator
# Designed & Developed by Assad - 2026

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

AS = {
    "isp-alpha": 65001,
    "isp-beta": 65002,
    "nablus": 65101,
    "ramallah": 65102,
    "jenin": 65103
}

RID = {
    "isp-alpha": "10.255.0.1",
    "isp-beta": "10.255.0.2",
    "nablus": "10.255.1.1",
    "ramallah": "10.255.2.1",
    "jenin": "10.255.3.1"
}

BRANCHES = ["nablus", "ramallah", "jenin"]

LINKS = [
    ("isp-alpha", "eth1", "nablus", "eth1", 1),
    ("isp-alpha", "eth2", "ramallah", "eth1", 2),
    ("isp-alpha", "eth3", "jenin", "eth1", 3),
    ("isp-beta", "eth1", "nablus", "eth2", 4),
    ("isp-beta", "eth2", "ramallah", "eth2", 5),
    ("isp-beta", "eth3", "jenin", "eth2", 6),
    ("isp-alpha", "eth4", "isp-beta", "eth4", 7)
]

peers = {r: {} for r in AS}
interfaces = {r: [] for r in AS}

for a, ai, b, bi, n in LINKS:
    ip1 = f"10.0.{n}.1"
    ip2 = f"10.0.{n}.2"

    interfaces[a].append((ai, ip1 + "/30"))
    interfaces[b].append((bi, ip2 + "/30"))

    peers[a][b] = (ip2, ai)
    peers[b][a] = (ip1, bi)


def static_route(router, destination, peer, distance):
    gateway, interface = peers[router][peer]

    return (
        f"ip route {RID[destination]}/32 "
        f"{gateway} {interface} {distance}"
    )


def static_config(router, backup):
    lines = []

    if router in BRANCHES:
        for dest in BRANCHES:
            if dest == router:
                continue

            lines.append(
                static_route(router, dest, "isp-alpha", 1)
            )

            if backup:
                lines.append(
                    static_route(router, dest, "isp-beta", 200)
                )

    else:
        other = (
            "isp-beta" if router == "isp-alpha"
            else "isp-alpha"
        )

        for dest in BRANCHES:
            lines.append(
                static_route(router, dest, dest, 1)
            )

            if backup:
                lines.append(
                    static_route(router, dest, other, 200)
                )

    return lines


def bgp_config(router):
    lines = []

    for i, branch in enumerate(BRANCHES, 1):
        lines.append(
            f"ip prefix-list LAB seq {i * 10} "
            f"permit {RID[branch]}/32"
        )

        lines.append(
            f"ip prefix-list P-{branch.upper()} "
            f"seq 10 permit {RID[branch]}/32"
        )

    if router in BRANCHES:
        for name, preference in [
            ("FROM-ALPHA", 200),
            ("FROM-BETA", 100)
        ]:
            lines.extend([
                f"route-map {name} permit 10",
                " match ip address prefix-list LAB",
                f" set local-preference {preference}",
                "exit",
                "!"
            ])

    lines.extend([
        f"router bgp {AS[router]}",
        f" bgp router-id {RID[router]}"
    ])

    for peer, (ip, _) in peers[router].items():
        lines.append(
            f" neighbor {ip} remote-as {AS[peer]}"
        )

    lines.append(" address-family ipv4 unicast")

    if router in BRANCHES:
        lines.append(f"  network {RID[router]}/32")

    for peer, (ip, _) in peers[router].items():
        lines.append(f"  neighbor {ip} activate")

        if router in BRANCHES:
            policy = (
                "FROM-ALPHA" if peer == "isp-alpha"
                else "FROM-BETA"
            )

            lines.append(
                f"  neighbor {ip} route-map {policy} in"
            )
            lines.append(
                f"  neighbor {ip} prefix-list "
                f"P-{router.upper()} out"
            )

        else:
            inbound = (
                f"P-{peer.upper()}"
                if peer in BRANCHES else "LAB"
            )

            lines.extend([
                f"  neighbor {ip} prefix-list {inbound} in",
                f"  neighbor {ip} prefix-list LAB out"
            ])

    lines.extend([
        " exit-address-family",
        "exit",
        "!"
    ])

    return lines


def generate(mode):
    config_dir = ROOT / "configs" / mode
    config_dir.mkdir(parents=True, exist_ok=True)

    topology_dir = ROOT / "topology"
    topology_dir.mkdir(exist_ok=True)

    daemon = "bgpd" if mode == "bgp" else "staticd"

    yaml = [
        f"name: assadnet-{mode}",
        "topology:",
        "  groups:",
        "    routers:",
        "      kind: frr",
        "      image: quay.io/frrouting/frr:containerlab-10.7.1",
        f"      daemons: [{daemon}]",
        "  nodes:"
    ]

    for router in AS:
        config = [
            "frr defaults traditional",
            f"hostname AssadNet-{router}",
            "log stdout",
            "!"
        ]

        if mode == "bgp":
            config += bgp_config(router)
        else:
            config += static_config(
                router, backup=(mode == "floating")
            )

        config.append("!")

        (config_dir / f"{router}.conf").write_text(
            "\n".join(config) + "\n"
        )

        yaml.extend([
            f"    {router}:",
            "      group: routers",
            f"      startup-config: ../configs/{mode}/{router}.conf",
            "      exec:",
            f"        - ip addr replace {RID[router]}/32 dev lo"
        ])

        for interface, ip in interfaces[router]:
            yaml.extend([
                f"        - ip link set {interface} up",
                f"        - ip addr replace {ip} dev {interface}"
            ])

    yaml.append("  links:")

    for a, ai, b, bi, _ in LINKS:
        yaml.append(
            f'    - endpoints: ["{a}:{ai}", "{b}:{bi}"]'
        )

    (topology_dir / f"{mode}.clab.yml").write_text(
        "\n".join(yaml) + "\n"
    )

    print(f"[SUCCESS] AssadNet {mode.upper()} generated")


print("=" * 50)
print("       ASSADNET CONFIGURATION ENGINE")
print("          Developed by Assad")
print("=" * 50)

for mode in ["static", "floating", "bgp"]:
    generate(mode)

print("=" * 50)
print("All network configurations generated.")
