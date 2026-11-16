# pcie link validation runbook

practical checks for confirming pcie link speed, width, and health on external gpu setups. all examples are illustrative homelab scenarios, not production captures.

## check current and negotiated link status

```
lspci -vvs 01:00.0 | grep -i 'lnksta\|lnkcap'
```

expected output fields:
- LnkCap: Speed 16GT/s (gen4), Width x16
- LnkSta: Speed 16GT/s (gen4), Width x16

if LnkSta shows lower speed or width than LnkCap, the link trained down. common causes: bad cable, missing retimer, slot bifurcation config mismatch.

illustrative example (not a measured result):
```
LnkCap: Speed 16GT/s (Gen4), Width x16, ASPM L0s L1
LnkSta: Speed 8GT/s (Gen3), Width x8, TrErr- Train- SlotClk+ DLActive-
```
this card trained at gen3 x8 instead of gen4 x16. half the bandwidth. check cable length and whether the host slot actually supports x16 bifurcation for this device.

## compare AER errors before and after load

capture AER counters, run a sustained load, capture again.

```
# before load
sudo cat /sys/bus/pci/devices/0000:01:00.0/aer_dev_correctable > /tmp/aer_before.txt
sudo cat /sys/bus/pci/devices/0000:01:00.0/aer_dev_fatal > /tmp/aer_fatal_before.txt

# run a repeatable load (gpu-burn for ~60s works fine)
gpu-burn 60

# after load
sudo cat /sys/bus/pci/devices/0000:01:00.0/aer_dev_correctable > /tmp/aer_after.txt
sudo cat /sys/bus/pci/devices/0000:01:00.0/aer_dev_fatal > /tmp/aer_fatal_after.txt

diff /tmp/aer_before.txt /tmp/aer_after.txt
diff /tmp/aer_fatal_before.txt /tmp/aer_fatal_after.txt
```

expected output fields in aer_dev_correctable:
- BadTLP, BadDLLP, RolloverErr, Timeout, NonFatalErr, CorrIntErr

each field shows a count. if correctable errors climb under load, the link is marginal. a few BadDLLP is tolerable on long passive cables. any fatal error means the link is not stable enough for real work.

illustrative example:
```
BadTLP 0 -> 0
BadDLLP 0 -> 3
RolloverErr 0 -> 0
```
three correctable BadDLLP after 60s of gpu-burn. not great, not catastrophic. on a passive oculink cable past 0.5m at gen4, this is expected. shorter cable or active retimer would fix it.

## preserve gpu visibility and temperature state

confirm the gpu is still enumerated and check thermal state:

```
nvidia-smi --query-gpu=index,name,pci.bus_id,temperature.gpu,power.draw --format=csv,noheader
```

expected output fields:
- index, name, pci.bus_id, temperature.gpu (C), power.draw (W)

illustrative example:
```
0, NVIDIA RTX A6000, 00000000:01:00.0, 72, 248.50
```

if nvidia-smi returns 'No devices were found' after a load test but lspci still shows the device, the driver crashed or the gpu fell off the bus. check dmesg for Xid errors. if lspci also lost the device, the link physically dropped. reseat or power cycle.

## what this does not tell you

- these checks confirm link training and basic stability. they do not measure actual throughput or latency.
- AER counters are cumulative per boot. if you need a clean baseline, reboot or echo 0 to the counters (needs root).
- correctable errors do not always mean data corruption. the pcie retry mechanism handles them. but high correctable error rates correlate with link instability under sustained load.
- none of this replaces a proper bit error rate test, which needs vendor tools or a protocol analyzer.
- gpu-burn is a compute stress test. it does not stress pcie bandwidth the way a large memcpy or nccl allreduce would. for bandwidth-specific stress, use cuda bandwidthTest or p2pBandwidthLatencyTest from the cuda samples.
