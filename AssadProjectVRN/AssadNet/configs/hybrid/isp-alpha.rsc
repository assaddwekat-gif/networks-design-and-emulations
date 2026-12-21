/system identity set name=ASSADNET-ISP-ALPHA
/ip address add address=10.0.1.1/30 interface=ether2
/ip address add address=10.0.2.1/30 interface=ether3
/ip address add address=10.0.3.1/30 interface=ether4
/ip address add address=10.0.7.1/30 interface=ether5
/routing bgp instance add name=AssadNet as=65001 router-id=10.255.0.1
/routing bgp connection add name=Nablus instance=AssadNet local.role=ebgp remote.address=10.0.1.2 remote.as=65101
/routing bgp connection add name=Ramallah instance=AssadNet local.role=ebgp remote.address=10.0.2.2 remote.as=65102
/routing bgp connection add name=Jenin instance=AssadNet local.role=ebgp remote.address=10.0.3.2 remote.as=65103
/routing bgp connection add name=ISP-Beta instance=AssadNet local.role=ebgp remote.address=10.0.7.2 remote.as=65002
