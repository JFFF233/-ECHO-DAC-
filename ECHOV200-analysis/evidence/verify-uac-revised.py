
from pathlib import Path
from struct import pack, unpack, unpack_from
import sys
sys.path.insert(0, str(Path.cwd()))
sys.path.insert(0, str(Path(".toolchain/python").absolute()))
from unicorn import (
    Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE,
    UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_HOOK_MEM_INVALID,
)
from unicorn.arm_const import (
    UC_CPU_ARM_CORTEX_M3, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_FP,
    UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_PRIMASK,
)
from patch_echo_uac_multiformat import (
    DMA_BUFFER_192, MODULE_RECORD, MODULE9_RECORD, PROFILE_V200, PROFILE_V300, PROFILE_V310,
)

if "firmware_path" not in globals():
    firmware_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("UAC-96-high-speed-revised/ECHOV200.IMG")
image = firmware_path.read_bytes()
base = unpack_from("<I", image, 0x200)[0]
load, run_address, length = unpack_from("<III", image, MODULE_RECORD)
if run_address == PROFILE_V200.code_base:
    profile = PROFILE_V200
    is_v300 = False
    is_v310 = False
elif run_address == PROFILE_V300.code_base:
    profile = PROFILE_V300
    is_v300 = True
    is_v310 = False
elif run_address == PROFILE_V310.code_base:
    profile = PROFILE_V310
    is_v300 = True
    is_v310 = True
else:
    raise ValueError(f"Unsupported module 11 runtime address: 0x{run_address:08X}")

m10 = profile.m10
m11 = profile.m11
ram = profile.ram
dma_ram = profile.dma_ram

revision = unpack_from("<H", image, profile.foff(0x8084C))[0]
rev_minor = revision & 0xFF
assert revision in (
    0x0206, 0x0207, 0x0208, 0x0209, 0x0210, 0x0211, 0x0212, 0x0213, 0x0214, 0x0215, 0x0216, 0x0217, 0x0218,
    0x0306, 0x0307, 0x0308, 0x0309, 0x0310, 0x0311, 0x0312, 0x0313, 0x0314, 0x0315, 0x0316, 0x0317, 0x0318, 0x0319, 0x0320, 0x0321, 0x0322, 0x0323, 0x0324, 0x0325, 0x0326, 0x0327, 0x0328, 0x0329, 0x0330,
), hex(revision)
rate_192 = rev_minor >= 0x08
pcm_32 = rev_minor >= 0x10
host_volume = rev_minor >= 0x12
rate_441 = rev_minor >= 0x13
stable_audio = rev_minor >= 0x14
five_rates = rev_minor >= 0x15
format_display = rev_minor >= 0x16
opt_audio = rev_minor >= 0x17
features = rev_minor >= 0x18
smooth = rev_minor >= 0x19
alt_24in32 = rev_minor >= 0x20
gapless = rev_minor >= 0x21
gapless_v2 = rev_minor >= 0x22
gapless_v3 = rev_minor >= 0x23
gapless_v4 = rev_minor >= 0x24
gapless_v5 = rev_minor >= 0x25
gapless_v6 = rev_minor >= 0x26
gapless_v7 = rev_minor >= 0x27
gapless_v8 = rev_minor >= 0x28
gapless_v9 = rev_minor >= 0x29

cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M3)
cpu.mem_map(0x03000000, 0x100000)
cpu.mem_map(0x40030000, 0x1000)
cpu.mem_map(0x60080000, 0x10000)
mod00_code_size = 179180 if is_v310 else (179136 if is_v300 else 178416)
mod00_data_offset = 0x593B8 if is_v310 else (0x5938C if is_v300 else 0x590BC)
mod00_data_size = 2645 if is_v300 else 2652
for offset, address, size in [
    (0x297cc, 0x03050000, mod00_code_size),
    (mod00_data_offset, 0x03004000, mod00_data_size),
    (profile.usb_code_offset, profile.usb_code_base, 4216),
    (profile.foff(0x7fb1c), ram(0x03024898), 130),
    (load-base+0x200, run_address, length),
    (profile.foff(0x8073c), ram(0x03024b60), 279),
]:
    cpu.mem_write(address,image[offset:offset+size])
if opt_audio:
    # 0217/0317 hosts the FS/HS USB descriptors at the tail of module 9, which
    # is always loaded before module 10/11 in USB mode.
    m9_load, m9_run, m9_len = unpack_from("<III", image, MODULE9_RECORD)
    m9_off = m9_load - base + 0x200
    cpu.mem_write(m9_run, image[m9_off:m9_off + m9_len])

STATE=ram(0x03024c78)
STREAM=dma_ram(0x0302f588)
RING=ram(0x03024ce8)
MUSIC=ram(0x0302dce8)
DMA_BUFFER=DMA_BUFFER_192 if rate_192 else dma_ram(0x0302dd88)
DMA_HALF_SIZE=4096 if rate_192 else 2048
USB_CLASS=ram(0x03024c1c)
USB=0x60080000
FIFO=USB+0x3000
CTRL=USB+0xb40
INT=USB+0xb48
SIZE=USB+0xb50
MASK=USB+0x81c
SP=0x03003e00
END=0x03003c00
REQUEST_BUF=0x03003800
REGS=(UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3)

FN_DMA_START = 0x0306048C if is_v300 else 0x03060220
FN_DAC_HELPER_1 = 0x03061466 if is_v300 else 0x030611FA
FN_HELPER_EC74 = 0x0306EF54 if is_v310 else (0x0306EF28 if is_v300 else 0x0306EC74)
FN_DAC_HELPER_2 = 0x0306133A if is_v300 else 0x030610CE
FN_DAC_I2C_WRITE = 0x0306116C if is_v300 else 0x03060F00
FN_AUDIO_RESUME = 0x03066EB8 if is_v310 else (0x03066E9C if is_v300 else 0x03066BA0)

def read(ptr,n):
    return bytes(cpu.mem_read(ptr,n))

def put(ptr,*values):
    cpu.mem_write(ptr,pack("<"+"I"*len(values),*values))

def word(ptr):
    return unpack("<I",read(ptr,4))[0]

def half(ptr):
    return unpack("<H",read(ptr,2))[0]

def invalid(uc,kind,address,size,value,ignored):
    print(f"MMIO unmapped {kind} {address:#x} @{uc.reg_read(UC_ARM_REG_PC):#x}",flush=True)
    return False
cpu.hook_add(UC_HOOK_MEM_INVALID,invalid)

def execute(entry,*args,stop=END,stack=()):
    for reg,value in zip(REGS,list(args)+[0]*(4-len(args))):
        cpu.reg_write(reg,value)
    cpu.reg_write(UC_ARM_REG_SP,SP)
    cpu.reg_write(UC_ARM_REG_LR,END|1)
    cpu.reg_write(UC_ARM_REG_PRIMASK,0)
    if stack:
        put(SP,*stack)
    cpu.emu_start(entry|1,stop,count=300000)
    assert cpu.reg_read(UC_ARM_REG_PC)==stop, (hex(entry),hex(cpu.reg_read(UC_ARM_REG_PC)))
    if stop==END:
        assert cpu.reg_read(UC_ARM_REG_SP)==SP
    return cpu.reg_read(UC_ARM_REG_R0)

# Hardware callbacks are modelled separately from the firmware under test.
def stub(addr, callback=None):
    cpu.mem_write(addr,b"\x70\x47")
    if callback is not None:
        cpu.hook_add(UC_HOOK_CODE,lambda a,b,c,d: callback(),begin=addr,end=addr)

def r(i):
    return cpu.reg_read(REGS[i])

def set_r(i,v):
    cpu.reg_write(REGS[i],v)

events=[]
dma_busy=False
ack_out_nak=True
stop_ack=False
ep_disabled=False

stub(m10(0x0307eeae), lambda: events.append(("ack",)))
stub(m10(0x0307eb72), lambda: events.append(("send",read(r(1),r(0)))))
def observe_control_transfer(*args):
    if read(r(0)+12,1)==b"\x01":
        events.append(("send_desc",half(r(0))))
cpu.hook_add(UC_HOOK_CODE,observe_control_transfer,begin=m10(0x0307ee00),end=m10(0x0307ee00))
if not opt_audio:
    stub(m11(0x03080382), lambda: events.append(("stop_dma",)))
stub(profile.fn_dma_is_busy, lambda: set_r(0, int(dma_busy)))
for address in (FN_DAC_HELPER_1, FN_HELPER_EC74, FN_DAC_HELPER_2):
    stub(address)
def dma():
    count=r(3)
    events.append(("dma",r(0),r(1),r(2),count,read(r(1),count*4)))
stub(FN_DMA_START,dma)
stub(profile.fn_dac_set_rate,lambda: events.append(("dac_rate",r(0))))
stub(profile.fn_i2s_set_rate,lambda: events.append(("i2s_rate",r(3),word(cpu.reg_read(UC_ARM_REG_SP)+4))))
if stable_audio:
    stub(profile.fn_dac_set_volume,lambda: events.append(("dac_vol",r(0))))
    stub(profile.fn_delay_10ms,lambda: events.append(("delay",r(0))))

def controller_write(uc,kind,addr,size,value,ignored):
    global ep_disabled
    if addr==USB+0x804 and value & 0x200:
        if ack_out_nak:
            put(USB+0x14,0x80)
    if addr==USB+0x804 and value & 0x400:
        put(USB+0x14,0)
    if addr==CTRL:
        if value&0x40000000 and value&0x08000000:
            put(INT,2)
            ep_disabled=True
        elif value&0x80000000:
            ep_disabled=False
cpu.hook_add(UC_HOOK_MEM_WRITE,controller_write,begin=USB+0x804,end=CTRL)
def controller_read(uc,kind,addr,size,value,ignored):
    if ep_disabled:
        put(CTRL,word(CTRL)&~0xc0000000)
cpu.hook_add(UC_HOOK_MEM_READ,controller_read,begin=CTRL,end=CTRL)

packet=b""
cursor=0
def fifo(uc,kind,addr,size,value,ignored):
    global cursor
    assert cursor+4<=len(packet)
    uc.mem_write(FIFO,packet[cursor:cursor+4])
    cursor+=4
cpu.hook_add(UC_HOOK_MEM_READ,fifo,begin=FIFO,end=FIFO)
def rx(payload,expected_size):
    global packet,cursor
    packet=payload+bytes(-len(payload)%4)
    cursor=0
    execute(word(USB_CLASS+0x28)&~1,2,1,len(payload),USB_CLASS)
    assert cursor==len(packet)
    if expected_size is not None:
        assert word(SIZE)==0x80000+expected_size
def setup(bm,cmd,value=0,index=0,length=0):
    cpu.mem_write(REQUEST_BUF,pack("<BBHHH",bm,cmd,value,index,length))
    return execute(word(USB_CLASS+0x18)&~1,REQUEST_BUF,USB_CLASS)
def poll():
    execute(m11(0x030801fc))
def current():
    return (word(STREAM)&255,word(STREAM+4)&255)
def wire(values,bits):
    return b"".join(x.to_bytes(bits//8,"little",signed=True) for x in values)
def converted(values,bits):
    return pack("<"+"i"*len(values),*(x<<(32-bits) for x in values))

execute(m10(0x0307f216))
execute(m11(0x0307fd00))
put(USB+0x24,147,0x00200093)
put(USB+0x48,0,308<<16)
EP0=ram(0x03024934)
CFG=word(EP0+0x24)
assert CFG==USB_CLASS
hs_config=word(CFG+0x10)
fs_config=word(CFG+0x14)
def set_speed(high_speed):
    put(USB+0x808,0 if high_speed else 2)
    execute(m10(0x0307f2dc),EP0)
    assert read(CFG,1)==bytes([3 if high_speed else 2])
def request(bm,cmd,value=0,index=0,length=0):
    cpu.mem_write(EP0+0x1c,pack("<BBHHH",bm,cmd,value,index,length))
    execute(m10(0x0307ef60),EP0)
def response(expected):
    assert events[-1]==("send",expected), events[-1]
for hs_speed in (False,True):
    set_speed(hs_speed)
    request(0x80,6,0x100,0,18)
    dev=events[-1][1]
    assert dev[:4]==b"\x12\x01\x00\x02"
    assert dev[4:8]==(b"\xef\x02\x01\x40" if hs_speed else b"\0\0\0\x40")
    assert dev[8:14]==pack("<3H",0x071b,0x320a,revision)
    request(0x80,6,0x600,0,10)
    other=b"\0\0\0\x40" if hs_speed else b"\xef\x02\x01\x40"
    response(b"\x0a\x06\x00\x02"+other+b"\x01\x00")
    for dtype,ptr in ((2,hs_config if hs_speed else fs_config),(7,fs_config if hs_speed else hs_config)):
        desc=bytearray(read(ptr,half(ptr+2)))
        hs_length = 290 if alt_24in32 else (336 if pcm_32 else 290 if rate_192 else 198)
        if host_volume:
            hs_length += 18
        fs_length = 359 if rate_441 else 230
        assert len(desc)==(hs_length if ptr==hs_config else fs_length)
        for max_len in (9,512):
            request(0x80,6,dtype<<8,0,max_len)
            n=min(max_len,len(desc))
            assert events[-2]==("send_desc",n)
            desc[1]=dtype
            assert read(ram(0x0302495c),n)==desc[:n]
            response(bytes(desc[:min(n,64)]))
            for p in range(64,n,64):
                execute(m10(0x0307f250),EP0,4)
                response(bytes(desc[p:min(n,p+64)]))
            if n>64:
                execute(m10(0x0307f250),EP0,4)
    request(0,9,1)
    assert read(STATE+2,1)==b"\x01" and events[-1]==("ack",)
    request(1,11,1,1)
    expected_mps = (388 if alt_24in32 else 196) if hs_speed else 192
    expected_mode=(0x09 if rate_441 and hs_speed else 1)
    assert current()[0]==expected_mode and word(CTRL)&0x7ff==expected_mps
    assert word(SIZE)==0x80000+expected_mps
    if hs_speed:
        assert word(CTRL)&0x80000000==0
        put(USB+0x808,0x100)
        execute(m10(0x0307f710),USB+0x840,4,0x10,2,stop=m10(0x0307f72e))
        assert word(CTRL)&0xa0000000==0xa0000000
    request(1,11,0,1)
    assert current()[0]==0
    poll()
    assert current()==(0,0)
    request(0,9,0)
print(f"[{profile.name}] Real USB firmware selected separate HS/FS configuration, opposite-speed and device qualifiers at each negotiated speed.",flush=True)

set_speed(True)
request(0,9,1)
request(0xa1,1,0x0200,0x0400,1)
response(b"\x01")
request(0xa1,1,0x0100,0x0400,4)
response(pack("<I",48000))
request(0xa1,2,0x0100,0x0400,2)
clock_rates=(44100,48000,88200,96000,192000) if five_rates else (44100,48000,88200,96000,176400,192000) if rate_441 else (48000,96000,192000) if rate_192 else (48000,96000)
response(pack("<H",len(clock_rates)))
clock_range=pack("<H",len(clock_rates))+b"".join(pack("<3I",rate,rate,0) for rate in clock_rates)
if len(clock_range) > 64:
    for ask_len in (len(clock_range), 256):
        request(0xa1,2,0x0100,0x0400,ask_len)
        received_range = events[-1][1]
        assert len(received_range) == 64
        for _ in range(64, len(clock_range), 64):
            execute(m10(0x0307f250), EP0, 4)
            received_range += events[-1][1]
        execute(m10(0x0307f250), EP0, 4)
        assert received_range == clock_range
else:
    for ask_len in ((len(clock_range), 256) if five_rates else (len(clock_range),)):
        request(0xa1,2,0x0100,0x0400,ask_len)
        response(clock_range)

def clock_rate(frequency):
    request(0x21,1,0x0100,0x0400,4)
    assert read(EP0,1)==b"\x03"
    assert half(ram(0x03024940))==4
    epbuf=word(ram(0x03024944))
    put(epbuf,frequency)
    cpu.mem_write(ram(0x03024942),pack("<H",4))
    execute(m10(0x0307f250),EP0,2)
    assert events[-1]==("ack",)
    assert read(EP0,1)==b"\x01"

copied=[]
stub(profile.fn_dma_rearm,lambda: copied.append((r(1),read(r(1),r(3)*4))))
if pcm_32:
    descriptors = []
    p = hs_config + 9
    while p < hs_config + half(hs_config+2):
        length = read(p,1)[0]
        assert length >= 2
        descriptors.append(read(p,length))
        p += length
    if alt_24in32:
        expected_alts = (
            (1, 2, 16, 388, 3),
            (2, 3, 24, 300, 2),
            (3, 4, 24, 392, 2),
            (4, 4, 32, 392, 2),
        )
        for alt_idx, subslot, bits, mps, interval in expected_alts:
            alt = next(i for i, d in enumerate(descriptors) if d[:5] == bytes((9, 4, 1, alt_idx, 1)))
            assert descriptors[alt+2] == bytes((6, 0x24, 2, 1, subslot, bits))
            assert descriptors[alt+3] == pack("<BBBBHB", 7, 5, 2, 9, mps, interval)
    else:
        alt = next(i for i, d in enumerate(descriptors) if d[:5] == b"\x09\x04\x01\x05\x01")
        assert descriptors[alt+2] == bytes((6,0x24,2,1,4,32))
        assert descriptors[alt+3] == pack("<BBBBHB",7,5,2,9,392,2)
    if host_volume:
        feature = next(d for d in descriptors if d[1:4] == b"\x24\x06\x03")
        assert feature == pack("<5B3IB",18,0x24,6,3,1,15,0,0,0)
        output = next(d for d in descriptors if d[1:4] == b"\x24\x03\x02")
        assert output[7] == feature[3]
        control = next(d for d in descriptors if d[:3] == b"\x09\x24\x01")
        assert unpack_from("<H",control,6)[0] == 9+8+17+18+12
def hs_mode_id(bits, rate):
    if rate_441:
        return (((bits // 8) - 1) << 3) | clock_rates.index(rate)
    return 7 + clock_rates.index(rate) if bits == 32 else 2 * clock_rates.index(rate) + (1 if bits == 16 else 2)

for rate in clock_rates:
    clock_rate(rate)
    request(0xa1,1,0x0100,0x0400,4)
    response(pack("<I",rate))
    if alt_24in32:
        alternates = ((1,16,388,3,16),(2,24,300,2,24),(3,24,392,2,32),(4,32,392,2,32))
    else:
        alternates=((3,16,388,3,16),(4,24,300,2,24)) if rate>=176400 else ((1,16,196,3,16),(2,24,294,3,24))
        if pcm_32:
            alternates += ((5,32,392,2,32),)
    for host_alt,bits,mps,interval,wire_bits in alternates:
        request(1,11,host_alt,1)
        mode=hs_mode_id(wire_bits, rate)
        assert current()[0]==mode and word(CTRL)&0x7ff==mps
        request(0x81,10,0,1,1)
        response(bytes([host_alt]))
        poll()
        execute(m11(0x0307ff56))
        assert word(MUSIC+8)==rate and word(MUSIC+0x9c)==bits
        assert word(MUSIC+12)==rate*8
        block_size=4096 if rate>=176400 else 2048
        assert word(STATE+0x40)==block_size//4
        put(STATE+0x44,rate*2)
        assert execute(m11(0x03080358))==1000
        if stable_audio:
            cpu.mem_write(0x0300411a, b"\x02\x02")
            cpu.reg_write(UC_ARM_REG_R6, 0)
            execute(m11(0x03080088),stop=m11(0x030800ac))
            assert events[-4:] == [("dac_vol", 0), ("i2s_rate", rate, 0x17), ("dac_rate", rate), ("delay", 1)], events[-4:]
            assert read(0x0300411a, 2) == b"\x00\x00"
        else:
            execute(m11(0x03080088),stop=m11(0x030800ac))
            assert events[-1]==("i2s_rate",rate,0x17)
            assert ("dac_rate",rate) in events[-3:]
        gold=[]
        put(USB+0x808,0)
        execute(m10(0x0307f710),USB+0x840,4,0x10,2,stop=m10(0x0307f72e))
        transfers_per_sec = 8000 >> (interval - 1)
        transactions = 82 if (stable_audio and interval == 2 and rate <= 96000) else (44 if rate >= 176400 else 41)
        accum=0
        for frame in range(transactions):
            put(USB+0x808,((frame*(1<<(interval-1)))&0x3fff)<<8)
            peak=(1<<(bits-1))
            accum += rate
            count = accum // transfers_per_sec
            accum %= transfers_per_sec
            samples=[(123*frame-637*i+peak//2)%peak*2-peak for i in range(count*2)]
            if frame&1:
                samples[-1]=-1
            gold+=samples
            wire_samples = [s << 8 for s in samples] if wire_bits != bits else samples
            rx(wire(wire_samples, wire_bits), mps)
            assert word(CTRL)&0x30000000==0x10000000
            cpu.reg_write(UC_ARM_REG_FP,ram(0x03024b5c))
            execute(m10(0x0307f6f8),USB+0x840,stop=m10(0x0307f710))
            assert word(SIZE)==0x80000+mps and word(CTRL)>>31
        expected=converted(gold,bits)
        assert read(RING,len(expected))==expected and word(STATE+0x14)==len(expected)
        assert rate<=48000 or len(expected)>=2048
        print(f"HS core: {bits}/{rate} (wire={wire_bits}), {transactions} consecutive transfers, PCM alignment and DMA format passed.",flush=True)
        if rate>48000 and wire_bits>=24:
            put(STATE+0x24,block_size//4)
            put(STATE+0x3c,0)
            cpu.mem_write(ram(0x03024b60),b"\x3c\0")
            cpu.mem_write(0x0302235e,b"\x01")
            cpu.reg_write(UC_ARM_REG_R5,STATE)
            execute(m11(0x03080116),stop=m11(0x0308011a))
            assert read(DMA_BUFFER,block_size)==expected[:block_size]
            assert read(DMA_BUFFER+DMA_HALF_SIZE,block_size)==bytes(block_size)
            cpu.mem_write(STATE+6,b"\0\0")
            copied.clear()
            execute(m11(0x0307fede))
            assert copied==[(DMA_BUFFER,expected[:block_size])]
            assert read(DMA_BUFFER+DMA_HALF_SIZE,block_size)==expected[block_size:2*block_size]
        request(1,11,0,1)
        poll()
        assert current()==(0,0)
request(1,11,5 if alt_24in32 else (6 if pcm_32 else 5 if rate_192 else 3),1)
assert current()==(0,0) and word(USB+0x900)&0x200000
print("HS DMA retained low sample bits, only valid host alternate settings accepted.",flush=True)

request(0x80,6,0x0304,0x0409,62)
raw=events[-1][1]
assert len(raw)==62 and raw[:2]==b"\x3e\x03"
vals=[]
for p in range(2,len(raw),6):
    digits=unpack_from("<3H",raw,p)
    assert all(x&0xf000==0xe000 for x in digits)
    vals.append((digits[0]&4095)|((digits[1]&4095)<<12)|((digits[2]&4095)<<24))
assert vals[0:2]==[clock_rates[-1],32 if pcm_32 else 24] and vals[2:4]==[0,0]
mask=0
for sample in unpack(f"<{block_size//4}I",expected[block_size:2*block_size]):
    mask|=sample
assert vals[7]==mask and vals[5:7]==[0,0]
if rate_441:
    # Verify diagnostic string 3 encodes 5-bit mode IDs and clock/dynamic flags.
    put(STREAM, 0x1d, 0x1d)
    cpu.mem_write(STREAM + 10, b"\x01")
    put(USB + 0x48, 1 << 19)
    request(0x80, 6, 0x0303, 0x0409, 18)
    status = events[-1][1]
    assert len(status) == 18 and status[:2] == b"\x12\x03"
    word0 = unpack_from("<H", status, 2)[0]
    assert (word0 & 0xf000) == 0xe000
    assert (word0 & 31) == 0x1d and ((word0 >> 5) & 31) == 0x1d
    assert (word0 & 0x400) != 0 and (word0 & 0x800) != 0
    put(USB + 0x48, 0)
    put(STREAM, 0, 0)
print("Fixed diagnostic details returned all ten fields as bounded UTF-16 data.",flush=True)

# Stop the old DMA without waiting in the audio task.
clock_rate(96000)
request(1,11,1,1)
poll()
execute(m11(0x0307ff56))
put(STATE+0x2c,1,1)
dma_busy=True
request(1,11,2,1)
ring_before=word(STATE+0x14)
poll()
mode_16_96 = hs_mode_id(16, 96000)
mode_24_96 = hs_mode_id(24, 96000)
assert current()==(mode_24_96,mode_16_96) and word(STATE+0x14)==ring_before
assert half(STATE+6)==4 and half(STATE+8)==3
assert ("stop_dma",) not in events
rx(bytes(288),300 if alt_24in32 else 294)
assert word(STATE+0x14)==ring_before
dma_busy=False
stub(profile.fn_audio_stop_helper)
poll()
assert current()==(mode_24_96,mode_24_96) and word(STATE+0x14)==word(STATE+0x18)==0
# Monitor a short ring while DMA is active, then resume after it stops.
put(STATE,1)
put(STATE+0x2c,1,1)
put(STATE+0x14,0x800)
put(STATE+0x18,0)
dma_busy=True
execute(m11(0x03080460))
if stable_audio:
    assert read(STATE,1)==b"\x03" and half(STATE+6)==4 and half(STATE+8)==3
    assert events[-1]==("dac_vol", 0)
    execute(m11(0x03080460))
    assert read(STATE,1)==b"\x03" and word(STATE+0x14)==0x800
    dma_busy=False
    execute(m11(0x03080460))
    assert read(STATE,1)==b"\x02" and word(STATE+0x14)==word(STATE+0x18)==word(STATE+0x1c)==0
    put(STATE+0x14,0x5000)
    stub(m11(0x030803f0),lambda:events.append(("resume",)))
    execute(m11(0x03080460))
    assert events[-1]==("resume",) and read(STATE,1)==b"\x01"
else:
    assert read(STATE,1)==b"\x02" and half(STATE+6)==4
    assert half(STATE+8)==3
    execute(m11(0x03080460))
    dma_busy=False
    put(STATE+0x14,0x7000)
    stub(m11(0x030803f0),lambda:events.append(("resume",)))
    execute(m11(0x03080460))
    assert events[-1]==("resume",) and read(STATE,1)==b"\x01"
print("DMA switch and underrun monitoring returned immediately while the channel was active.",flush=True)

# Check the fast reader against the original byte semantics across wrap.
put(STREAM,0,0)
def ring_data(start,data):
    a=min(len(data),0x9000-start)
    cpu.mem_write(RING+start,data[:a])
    if a<len(data):cpu.mem_write(RING,data[a:])
for start in (0,8,0x8ff8,0x8fe0):
    for available in (0,8,16,2040,2048,2056,4096):
        for requested in (0,8,16,2048):
            payload=bytes((i*17+39)&255 for i in range(available))
            ring_data(start,payload)
            put(STATE+0x14,(start+available)%0x9000)
            put(STATE+0x18,start,0)
            cpu.mem_write(DMA_BUFFER,bytes([0xac])*4096)
            got=execute(m11(0x0307fe2e),DMA_BUFFER,requested)
            count=min(available,requested)
            assert got==count
            assert read(DMA_BUFFER,count)==payload[:count]
            assert read(DMA_BUFFER+count,4096-count)==bytes([0xac])*(4096-count)
            assert word(STATE+0x18)==(start+count)%0x9000
            assert word(STATE+0x1c)==count
for requested in (1,7,19,2047):
    payload=bytes((i*29+9)&255 for i in range(2056))
    ring_data(0x8ff8,payload)
    put(STATE+0x14,(0x8ff8+len(payload))%0x9000)
    put(STATE+0x18,0x8ff8,0)
    got=execute(m11(0x0307fe2e),DMA_BUFFER+1,requested)
    assert got==requested and read(DMA_BUFFER+1,requested)==payload[:requested]
print("Fast ring reader preserved full, short, zero, unaligned and wrapped input behavior.",flush=True)
# Legacy interrupt bits acknowledge without entering the audio extension.
put(CTRL,0x1234)
execute(m10(0x0307f710),USB+0x840,4,0xe,2,stop=m10(0x0307f72e))
assert word(INT)==0xe and word(CTRL)==0x1234
print("Shared USB handler preserved legacy endpoint error acknowledgements.",flush=True)

if rate_192:
    # Exercise both orders of clock and interface requests. At 176.4/192 kHz a
    # lower-bandwidth alternate stays selected while its PCM path is idle.
    request(0,9,1)
    poll()
    for high_rate, low_rate in (((192000, 44100), (192000, 48000)) if five_rates else ((176400, 44100), (192000, 48000)) if rate_441 else ((192000, 48000),)):
        clock_rate(high_rate)
        if alt_24in32:
            for alt_idx, alt_bits, alt_wire, alt_mps in ((1, 16, 16, 388), (2, 24, 24, 300), (3, 24, 32, 392), (4, 32, 32, 392)):
                high_m = hs_mode_id(alt_wire, high_rate)
                low_m = hs_mode_id(alt_wire, low_rate)
                clock_rate(high_rate)
                request(1,11,alt_idx,1)
                assert current()[0]==high_m and (word(CTRL)&0x7ff)==alt_mps
                poll()
                execute(m11(0x0307ff56))
                assert current()==(high_m,high_m) and word(MUSIC+8)==high_rate and word(MUSIC+0x9c)==alt_bits
                clock_rate(low_rate)
                assert current()[0]==low_m and (word(CTRL)&0x7ff)==alt_mps
                poll()
                execute(m11(0x0307ff56))
                assert current()==(low_m,low_m) and word(MUSIC+8)==low_rate and word(MUSIC+0x9c)==alt_bits
                request(0x81,10,0,1,1)
                response(bytes([alt_idx]))
                clock_rate(high_rate)
                assert current()[0]==high_m and (word(CTRL)&0x7ff)==alt_mps
                request(1,11,0,1)
                poll()
        else:
            request(1,11,2,1)
            assert current()==(0,0) and (word(CTRL)&0x7ff)==294
            request(0x81,10,0,1,1)
            response(b"\x02")
            request(1,11,4,1)
            high_24 = hs_mode_id(24, high_rate)
            low_24 = hs_mode_id(24, low_rate)
            assert current()[0]==high_24 and (word(CTRL)&0x7ff)==300
            poll()
            assert current()==(high_24,high_24)
            clock_rate(low_rate)
            assert current()[0]==low_24 and (word(CTRL)&0x7ff)==300
            request(0x81,10,0,1,1)
            response(b"\x04")
            clock_rate(high_rate)
            assert current()[0]==high_24 and (word(CTRL)&0x7ff)==300
            request(1,11,0,1)
            poll()

    if pcm_32:
        alt_32 = 4 if alt_24in32 else 5
        request(1,11,alt_32,1)
        assert current()[0]==hs_mode_id(32, 192000) and (word(CTRL)&0x7ff)==392
        for rate in clock_rates:
            mode = hs_mode_id(32, rate)
            clock_rate(rate)
            poll()
            execute(m11(0x0307ff56))
            assert current()==(mode,mode)
            assert word(MUSIC+8)==rate and word(MUSIC+0x9c)==32
        if rate_441:
            # Invalid clock rates (including removed 176.4 kHz in 0215) must leave the active clock unchanged.
            for bad_rate in ((32000, 176400) if five_rates else (32000,)):
                clock_rate(bad_rate)
                request(0xa1,1,0x0100,0x0400,4)
                response(pack("<I",192000))
        request(1,11,0,1)
        poll()

    # Run the stock startup path as well as the DMA callback tested above.
    alt_24_192 = 2 if alt_24in32 else 4
    alt_16_192 = 1 if alt_24in32 else 3
    alt_32_192 = 4 if alt_24in32 else 5
    request(1,11,alt_24_192,1)
    poll()
    execute(m11(0x0307ff56))
    if rev_minor >= 0x09:
        # An odd 49-frame packet crosses the ring end after its first frame.
        start = 0x8ff8
        samples = [(-1)**i * (0x1234ff - 0x101 * i) for i in range(98)]
        payload = wire(samples, 24)
        expected = converted(samples, 24)
        put(STATE+0x14, start, start)
        if opt_audio:
            cpu.mem_write(dma_ram(0x0302ed88), b"\xa5" * len(payload))
        rx(payload, 300)
        end = len(expected) - 8
        assert word(STATE+0x14) == end
        assert read(RING+start, 8) + read(RING, end) == expected
        if opt_audio:
            # Zero-copy direct FIFO2->RING must not touch STAGING at all.
            assert read(dma_ram(0x0302ed88), len(payload)) == b"\xa5" * len(payload)
            # Trailing partial-frame bytes must still drain the full FIFO cleanly.
            put(STATE+0x14, 0, 0)
            rx(payload + b"\xde\xad", 300)
            assert word(STATE+0x14) == len(expected)
            assert read(RING, len(expected)) == expected
            # Exercise 16-bit and 32-bit direct FIFO2->RING cross-wrap across 0x9000.
            wrap_cases = ((alt_16_192, 16), (3, 32), (alt_32_192, 32)) if alt_24in32 else ((alt_16_192, 16), (alt_32_192, 32))
            for alt, bits in wrap_cases:
                request(1, 11, alt, 1)
                poll()
                execute(m11(0x0307ff56))
                wstart = 0x8ff0
                wsamples = [(-1)**i * (0x12340000 - 0x01010100 * i) for i in range(16)]
                if bits == 16:
                    wsamples = [(-1)**i * (0x1234 - 0x101 * i) for i in range(16)]
                wpayload = wire(wsamples, bits)
                wexpected = converted(wsamples, bits)
                put(STATE+0x14, wstart, wstart)
                rx(wpayload, None)
                wend = len(wexpected) - 16
                assert word(STATE+0x14) == wend, f"bits={bits} got {word(STATE+0x14):#x} != {wend:#x}"
                assert read(RING+wstart, 16) + read(RING, wend) == wexpected
            # Static Capstone check: no backward/out-of-slot cbz/cbnz in opt helpers.
            from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
            md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
            for slot_s, slot_e in ((m11(0x0307FC2C), m11(0x0307FC78)), (m11(0x0307FF10), m11(0x0307FF48)), (m11(0x030803C8), m11(0x030803F0))):
                insns = list(md.disasm(read(slot_s, slot_e - slot_s), slot_s))
                addrs = {i.address for i in insns}
                for i in insns:
                    if i.mnemonic in ("cbz", "cbnz"):
                        tgt = int(i.op_str.split("#")[1], 16)
                        assert slot_s <= tgt < slot_e and tgt in addrs, f"Bad {i.mnemonic} at {i.address:#x} -> {tgt:#x}"
            request(1, 11, alt_24_192, 1)
            poll()
            execute(m11(0x0307ff56))
            put(STATE+0x14, end, start)
        else:
            assert read(dma_ram(0x0302ed88), len(payload)) == payload

        # A full ring preserves the data already queued.
        put(STATE+0x18, end+8)
        previous = read(RING, 0x9000)
        dropped = word(STREAM+32)
        rx(payload, 300)
        assert read(RING, 0x9000) == previous
        assert word(STATE+0x14) == end and word(STREAM+32) == dropped+1
        put(STATE+0x14, 0, 0)
    data=pack("<1024I",*(0x11223300+i*0x100 for i in range(1024)))
    ring_data(0,data*2)
    put(STATE+0x14,len(data)*2)
    cpu.reg_write(UC_ARM_REG_R6,0)
    execute(m11(0x030800d2),stop=m11(0x03080132))
    assert events[-1]==("dma",5,DMA_BUFFER+4096,0x40030024,1024,bytes(4096))
    assert read(DMA_BUFFER,4096)==data

    # Use the stock divider and DAC rate selection with modelled MMIO.
    resident_offset=0x297cc
    restore_fns = (
        ((profile.fn_dac_set_rate,2),(profile.fn_i2s_set_rate,2),(profile.fn_dac_set_volume,2))
        if stable_audio
        else ((profile.fn_dac_set_rate,2),(profile.fn_i2s_set_rate,2))
    )
    for address,fn_len in restore_fns:
        start=resident_offset+address-0x03050000
        cpu.mem_write(address,image[start:start+fn_len])
    for address in (0x03052688,0x030527d4,0x03052a10,0x0305272e,0x03052154,0x03052128,0x030526f8):
        stub(address)
    pll_selections=[]
    dac_writes=[]
    stub(0x030515ee,lambda: pll_selections.append((r(0),r(1),r(2))))
    stub(FN_DAC_I2C_WRITE,lambda: dac_writes.append((r(0),r(1))))
    cpu.ctl_flush_tb()
    stock_rate_checks = (
        (
            (44100, 0x00033f3f, (2, 7, 1), 1),
            (48000, 0x00033f3f, (2, 7, 2), 2),
            (88200, 0x00013f3f, (3, 7, 1), 3),
            (96000, 0x00033f3f, (3, 7, 2), 4),
            (192000, 0x00013f3f, (4, 7, 2), 6),
        )
        if five_rates
        else (
            (44100, 0x00033f3f, (2, 7, 1), 1),
            (48000, 0x00033f3f, (2, 7, 2), 2),
            (88200, 0x00013f3f, (3, 7, 1), 3),
            (96000, 0x00033f3f, (3, 7, 2), 4),
            (176400, 0x00013f3f, (4, 7, 1), 5),
            (192000, 0x00013f3f, (4, 7, 2), 6),
        )
        if rate_441
        else ((192000, 0x00013f3f, (4, 7, 2), 6),)
    )
    for check_rate, expected_ckr, expected_pll, expected_dac in stock_rate_checks:
        put(MUSIC+8, check_rate)
        dac_writes.clear()
        pll_selections.clear()
        cpu.reg_write(UC_ARM_REG_R6, 0)
        execute(m11(0x03080088),stop=m11(0x030800ac))
        assert word(0x40030000)==0x401f and word(0x40030008)==expected_ckr, (check_rate, hex(word(0x40030008)))
        assert pll_selections[-1]==expected_pll and (0x1000b, expected_dac) in dac_writes, (check_rate, pll_selections, dac_writes)
        if stable_audio:
            assert dac_writes[:2] == [(0x90001, 0xff), (0x90002, 0xff)], dac_writes[:4]
    if five_rates:
        print("All five rates (44.1/48/88.2/96/192 kHz) matched stock I2S divider, PLL and CS43198 DAC rate registers.",flush=True)
    elif rate_441:
        print("All six rates (44.1/48/88.2/96/176.4/192 kHz) matched stock I2S divider, PLL and CS43198 DAC rate registers.",flush=True)
    else:
        print("192 kHz clock control, stock I2S divider, DAC rate register and 4 KiB DMA startup passed.",flush=True)

    request(1,11,0,1)
    poll()
    set_speed(False)
    request(0,9,1)
    fs_formats = (
        ((1,16,48000,192),(2,24,48000,288),(3,16,96000,384),
         (4,16,44100,180),(5,24,44100,270),(6,16,88200,356))
        if rate_441
        else ((1,16,48000,192),(2,24,48000,288),(3,16,96000,384))
    )
    for alternate,bits,rate,packet_size in fs_formats:
        request(1,11,alternate,1)
        poll()
        execute(m11(0x0307ff56))
        assert current()==(alternate,alternate)
        assert word(MUSIC+8)==rate and word(MUSIC+0x9c)==bits
        assert word(CTRL)&0x7ff==packet_size
        frames_lo = rate // 1000
        frames_hi = (rate + 999) // 1000
        samples = [-1, 1] * frames_hi
        rx(wire(samples, bits), packet_size)
        values = converted(samples, bits)
        assert read(RING, len(values)) == values
        if frames_lo != frames_hi:
            short_samples = [-3, 5] * frames_lo
            rx(wire(short_samples, bits), packet_size)
            short_values = converted(short_samples, bits)
            assert read(RING + len(values), len(short_values)) == short_values
        request(1,11,0,1)
        poll()
    invalid_fs_alt = len(fs_formats) + 1
    request(1,11,invalid_fs_alt,1)
    assert word(USB+0x900)&0x200000 and current()==(0,0)
    print(f"All {len(fs_formats)} full-speed formats passed; full-speed alternate {invalid_fs_alt} stalled.",flush=True)

if pcm_32 and not host_volume:
    for bits in (16,24,32):
        peak = 1 << (bits-1)
        samples = [-peak, -peak+1, -513, -61, -2, -1, 0, 1, 2, 61, 513, peak-2, peak-1]
        # Legacy 16-bit input can gain fractional bits in the existing
        # left-aligned 24-bit volume path.
        width = max(24,bits)
        input_words = [x << (width-bits) for x in samples]
        put(MUSIC+0x9c,bits)
        put(STATE+0x24,len(samples))
        for gain,mute,output in [(g,0,1) for g in range(61)] + [(255,0,1),(60,1,1),(60,0,0)]:
            cpu.mem_write(ram(0x03024b60),bytes((gain,mute)))
            cpu.mem_write(0x0302235e,bytes((output,)))
            cpu.mem_write(DMA_BUFFER,converted(samples,bits))
            execute(m11(0x0307fd7c),DMA_BUFFER,STATE+0x24)
            scale = min(gain,60) if output and not mute else 0
            scaled = [(abs(x)*scale//60)*(-1 if x<0 else 1) for x in input_words]
            assert read(DMA_BUFFER,len(samples)*4) == converted(scaled,width), (bits,gain,mute,output)
            assert word(STATE+0x34) == scaled.count(0)
            assert word(STATE+0x38) == int(len(scaled)-scaled.count(0)>=2)
    print("16-, 24- and 32-bit gain, signed endpoints, low bits and mute passed.",flush=True)

if pcm_32:
    # Exercise the real enumeration callback and the stock physical key
    # handler. Only the two DAC register writes are modelled.
    for hs in (False,True):
        cpu.mem_write(STATE+4,b"\0")
        set_speed(hs)
        enabled = not hs or rev_minor >= 0x11
        assert read(STATE+4,1) == bytes((int(enabled),))
        for before,key,after,attenuation in (
            (60,0x10000020,61,59),
            (60,0x10000010,59,61),
            (1,0x10000010,0,255),
            (0,0x10000020,1,200),
            (120,0x10000020,120,None),
            (0,0x10000010,0,None),
        ):
            cpu.mem_write(0x0302235e,bytes((before,)))
            dac_writes.clear()
            execute(m11(0x030802ce),key)
            assert read(0x0302235e,1) == bytes((after if enabled else before,))
            expected = [(0x90001,attenuation),(0x90002,attenuation)] if enabled and attenuation is not None else []
            assert dac_writes == expected
    print("USB-speed connection state and the native volume keys matched the expected DAC writes.",flush=True)

if host_volume:
    FEATURE = 0x0300
    MUTE = 0x0100
    VOLUME = 0x0200
    GAIN_ONE = 1 << 30
    def decibels(db):
        return pack("<h", int(db * 256))

    def write_host_control(control, data, received=None):
        request(0x21,1,control,FEATURE,len(data))
        assert read(EP0,1) == b"\x03" and half(EP0+12) == len(data)
        cpu.mem_write(word(EP0+16),data)
        cpu.mem_write(EP0+14,pack("<H",len(data) if received is None else received))
        execute(m10(0x0307f250),EP0,2)
        if received is None or received >= len(data):
            assert events[-1] == ("ack",)

    for hs in (False, True):
        set_speed(hs)
        request(0,9,1)
        get_cur = 1 if hs else 0x81
        request(0xa1,get_cur,VOLUME,FEATURE,2)
        response(decibels(0))
        request(0xa1,get_cur,MUTE,FEATURE,1)
        response(b"\0")
        if hs:
            limits = b"\x01\x00" + decibels(-96) + decibels(0) + decibels(1)
            request(0xa1,2,VOLUME,FEATURE,2)
            response(limits[:2])
            request(0xa1,2,VOLUME,FEATURE,8)
            response(limits)
        else:
            for command, level in ((0x82,-96),(0x83,0),(0x84,1)):
                request(0xa1,command,VOLUME,FEATURE,2)
                response(decibels(level))

        for sent, reported in ((-20,-20),(-23.5,-24),(-100,-96),(3,0),(-128,-128)):
            write_host_control(VOLUME,decibels(sent))
            request(0xa1,get_cur,VOLUME,FEATURE,2)
            response(decibels(reported))
            gain = unpack("<i",read(STREAM+64,4))[0] + GAIN_ONE
            assert abs(gain / GAIN_ONE - (0 if reported == -128 else 10**(reported/20))) < 1e-8

        write_host_control(VOLUME,decibels(-20))
        write_host_control(VOLUME,decibels(0),received=1)
        write_host_control(VOLUME,decibels(0),received=3)
        request(0xa1,get_cur,VOLUME,FEATURE,2)
        response(decibels(-20))
        for value, expected_mute in ((1,1),(2,1),(0,0)):
            write_host_control(MUTE,bytes([value]))
            request(0xa1,get_cur,MUTE,FEATURE,1)
            response(bytes([expected_mute]))
        for bm, command, control, entity, length in (
            (0xa1, get_cur, VOLUME+1, FEATURE, 2),
            (0xa1, get_cur, VOLUME, FEATURE+1, 2),
            (0xa1, 2 if hs else 0x82, MUTE, FEATURE, 1),
            (0x21, 1, VOLUME, FEATURE, 1),
            (0x21, 1, VOLUME, FEATURE, 0),
        ):
            endpoint = USB + (0x900 if bm & 0x80 or not length else 0xb00)
            put(endpoint,word(endpoint)&~0x200000)
            request(bm,command,control,entity,length)
            assert word(endpoint)&0x200000, (hs,bm,command,control,entity,length)
        request(0x21,0x0a,0,2,0)
        assert events[-1] == ("ack",)
        set_speed(hs)
        request(0xa1,get_cur,VOLUME,FEATURE,2)
        response(decibels(0))
    print("UAC1 and UAC2 host volume/mute, limits, silence, invalid requests and reconnect reset passed.",flush=True)

    # Exercise the stock 48 kHz restart with a full audio ring. Earlier
    # monitor checks stubbed its entry point, so restore the first halfword.
    resume = m11(0x030803f0)
    offset = load-base+0x200+resume-run_address
    cpu.mem_write(resume,image[offset:offset+2])
    stub(0x0305094e)
    stub(FN_AUDIO_RESUME)
    cpu.ctl_flush_tb()
    dma_volume_cases = (
        ((False,44100,24,5),(False,48000,16,1),(True,44100,16,1),(True,48000,16,1),
         (True,88200,24,2),(True,96000,24,3),(True,192000,32,4))
        if alt_24in32
        else ((False,44100,24,5),(False,48000,16,1),(True,44100,16,1),(True,48000,16,1),
              (True,88200,24,2),(True,96000,24,2),(True,192000,32,5))
        if five_rates
        else ((False,44100,24,5),(False,48000,16,1),(True,44100,16,1),(True,48000,16,1),
              (True,88200,24,2),(True,96000,24,2),(True,176400,24,4),(True,192000,32,5))
        if rate_441
        else ((False,48000,16,1),(True,48000,16,1),(True,96000,24,2),(True,192000,32,5))
    )
    for hs, rate, bits, alternate in dma_volume_cases:
        set_speed(hs)
        request(0,9,1)
        write_host_control(VOLUME,decibels(-20))
        if hs:
            clock_rate(rate)
        request(1,11,alternate,1)
        poll()
        execute(m11(0x0307ff56))
        request(0xa1,1 if hs else 0x81,VOLUME,FEATURE,2)
        response(decibels(-20))
        count = word(STATE+0x40)
        peak = 1 << (bits-1)
        samples = ([-peak,-peak+1,-513,-61,-2,-1,0,1,2,61,513,peak-1] * count)[:count]
        width = max(24,bits)
        for db, mute, local_enabled in ((0,0,1),(-20,0,1),(-96,0,1),(-128,0,1),
                                        (-20,1,1),(-20,0,0),(-20,0,1)):
            write_host_control(VOLUME,decibels(db))
            write_host_control(MUTE,bytes([mute]))
            cpu.mem_write(0x0302235e,bytes([local_enabled]))
            gain = unpack("<i",read(STREAM+64,4))[0] + GAIN_ONE
            if mute or not local_enabled:
                gain = 0
            if opt_audio:
                if gain == GAIN_ONE:
                    gold = converted(samples, bits)
                    scaled = [x << (32 - bits) for x in samples]
                elif gain == 0:
                    gold = bytes(count * 4)
                    scaled = [0] * count
                else:
                    scaled = [((x << (32 - bits)) * (gain << 1) + (1 << 30)) >> 31 for x in samples]
                    gold = pack("<" + "i" * len(scaled), *scaled)
            else:
                scaled = [(abs(x) * gain * (1 << (width-bits)) // GAIN_ONE) * (-1 if x < 0 else 1)
                          for x in samples]
                gold = converted(scaled,width)
            ring_data(0,converted(samples,bits)*2)
            put(STATE+0x14,count*8,0)
            put(STATE+0x20,0,count)
            put(STATE+0x3c,0)
            cpu.mem_write(STATE+6,bytes(4))
            if rate > 48000:
                cpu.reg_write(UC_ARM_REG_R5,STATE)
                execute(m11(0x03080116),stop=m11(0x0308011a))
                copied.clear()
            execute(m11(0x0307fede))
            actual = copied[-1][1] if rate > 48000 else events[-1][-1]
            assert actual == gold, (hs,rate,bits,db,mute,local_enabled)
            assert word(STATE+0x34) == scaled.count(0)
            assert word(STATE+0x38) == int(count-scaled.count(0)>=2)
        if rate <= 48000:
            put(STATE+0x14,count*8,0)
            cpu.mem_write(STATE+6,pack("<HH",4,3))
            execute(resume)
            dma_event = next(e for e in reversed(events) if e[0] == "dma")
            assert dma_event[-1] == bytes(count*4)
            execute(m11(0x0307fede))
            assert events[-1][-1] == gold
        request(1,11,0,1)
        poll()
    print("Host attenuation and mute reached real DMA paths across all supported sample rates, including underrun restart.",flush=True)

if stable_audio:
    # Verify 0214 startup ring re-centering and +/- 1 frame adaptive drift control.
    set_speed(True)
    request(0,9,1)
    clock_rate(192000)
    request(1,11,4 if alt_24in32 else 5,1)
    poll()
    execute(m11(0x0307ff56))
    write_host_control(VOLUME, decibels(0))
    write_host_control(MUTE, b"\x00")
    cpu.mem_write(0x0302235e, b"\x01")
    # 1. Startup re-centering: ring filled to 0x8800 (94%) centers to 0x4800 before prime_dma.
    frames = [pack("<ii", i + 1, -(i + 1)) for i in range(0x9000 // 8)]
    ring_bytes = b"".join(frames)
    cpu.mem_write(RING, ring_bytes)
    put(STATE+0x14, 0x8800, 0)
    put(STATE+0x24, 1024)
    put(STATE+0x3c, 0)
    cpu.mem_write(STATE+6, bytes(4))
    cpu.reg_write(UC_ARM_REG_R5, STATE)
    execute(m11(0x03080116), stop=m11(0x0308011a))
    # Centering set read_pos = 0x8800 - 0x4800 = 0x4000, then prime_dma read 0x1000 -> read_pos = 0x5000.
    assert word(STATE+0x18) == 0x5000, hex(word(STATE+0x18))
    assert read(DMA_BUFFER, 0x1000) == ring_bytes[0x4000:0x5000]
    # 2. Positive clock drift (avail = 0x7800 > 0x7000): drops exactly 1 stereo frame (8 bytes).
    put(STATE+0x14, 0x7800, 0)
    put(STATE+0x3c, 0)
    copied.clear()
    execute(m11(0x0307fede))
    assert word(STATE+0x18) == 0x1008, hex(word(STATE+0x18))
    assert read(DMA_BUFFER + DMA_HALF_SIZE, 0x1000) == ring_bytes[8:0x1008]
    # 3. Negative clock drift (avail = 0x1800 in [0x1400, 0x2000)): duplicates last stereo frame.
    put(STATE+0x14, 0x1800, 0)
    put(STATE+0x3c, 0)
    copied.clear()
    execute(m11(0x0307fede))
    assert word(STATE+0x18) == 0x0ff8, hex(word(STATE+0x18))
    expected_dup = ring_bytes[0:0x0ff8] + ring_bytes[0x0ff0:0x0ff8]
    assert read(DMA_BUFFER + DMA_HALF_SIZE, 0x1000) == expected_dup
    # 4. Normal band (avail = 0x4800 in [0x2000, 0x7000]): bit-perfect unmodified read.
    put(STATE+0x14, 0x4800, 0)
    put(STATE+0x3c, 0)
    execute(m11(0x0307fede))
    assert word(STATE+0x18) == 0x1000, hex(word(STATE+0x18))
    assert read(DMA_BUFFER + DMA_HALF_SIZE, 0x1000) == ring_bytes[0:0x1000]
    if opt_audio:
        # 5. Cross-wrap 4 KiB read at 0 dB, -20 dB (preserving low 8 bits on 16-bit),
        #    muted ring-advance without copy, and short-block zero tail.
        put(STATE+0x14, 0x3800, 0x8800)  # avail = 0x4000, wraps across 0x9000 mid-block
        put(STATE+0x3c, 0)
        execute(m11(0x0307fede))
        assert word(STATE+0x18) == 0x0800
        assert read(DMA_BUFFER + DMA_HALF_SIZE, 0x1000) == ring_bytes[0x8800:0x9000] + ring_bytes[0:0x0800]
        # Muted cross-wrap: advances read_pos cleanly and zeroes full 4 KiB DMA half.
        write_host_control(MUTE, b"\x01")
        cpu.mem_write(DMA_BUFFER + DMA_HALF_SIZE, b"\xee" * 0x1000)
        put(STATE+0x14, 0x3800, 0x8800)
        put(STATE+0x3c, 0)
        execute(m11(0x0307fede))
        assert word(STATE+0x18) == 0x0800
        assert read(DMA_BUFFER + DMA_HALF_SIZE, 0x1000) == bytes(0x1000)
        assert word(STATE+0x34) == 1024 and word(STATE+0x38) == 0
        # Short block (avail = 0x0400 < 0x1000): copies 0x400, fast-zeroes 0xC00 tail.
        write_host_control(MUTE, b"\x00")
        cpu.mem_write(DMA_BUFFER + DMA_HALF_SIZE, b"\xee" * 0x1000)
        put(STATE+0x14, 0x0400, 0)
        put(STATE+0x3c, 0)
        execute(m11(0x0307fede))
        assert word(STATE+0x18) == 0x0400
        assert read(DMA_BUFFER + DMA_HALF_SIZE, 0x1000) == ring_bytes[:0x0400] + bytes(0x0C00)
        assert word(STATE+0x34) == 768 and word(STATE+0x38) == 1
        # Verify 16-bit attenuated sample preserves sub-24-bit precision in low 8 bits.
        write_host_control(VOLUME, decibels(-20))
        gain_m20 = unpack("<i", read(STREAM + 64, 4))[0] + GAIN_ONE
        s16 = [12345, -12345] * 512
        cpu.mem_write(RING, converted(s16, 16))
        put(STATE+0x14, 0x4800, 0)
        put(STATE+0x3c, 0)
        execute(m11(0x0307fede))
        out0 = unpack_from("<i", read(DMA_BUFFER + DMA_HALF_SIZE, 8), 0)[0]
        assert (out0 & 0xFF) != 0, hex(out0)
        assert out0 == ((12345 << 16) * (gain_m20 << 1) + (1 << 30)) >> 31
        write_host_control(VOLUME, decibels(0))
        print("0217/0317 zero-copy RX, wrap-split fused DMA, fast memset zero and 32-bit rounded volume passed.", flush=True)
    request(1,11,0,1)
    poll()
    print("Startup ring re-centering and +/- 1 frame adaptive drift tracking passed.", flush=True)

if format_display:
    from extract_echo import rockchip_crc32

    assert unpack_from("<I", image, len(image) - 4)[0] == rockchip_crc32(memoryview(image)[:-4])
    mod9_load, mod9_run, mod9_len = unpack_from("<III", image, MODULE9_RECORD)
    mod9_offset = mod9_load - base + 0x200
    mod11_offset = load - base + 0x200
    assert mod9_run == profile.ui_code_base
    assert mod9_run + mod9_len <= profile.ui_code_limit
    assert mod9_offset >= mod11_offset + length
    assert mod9_offset + mod9_len <= profile.padding_end

    cpu.mem_write(mod9_run, image[mod9_offset:mod9_offset + mod9_len])
    if is_v310:
        cpu.mem_write(0x03047678, image[0x00084468:0x00084468 + 41])
    elif is_v300:
        cpu.mem_write(0x03047678, image[0x000842E8:0x000842E8 + 41])
    else:
        cpu.mem_write(0x03047670, image[0x000824CC:0x000824CC + 40])

    ui_flags = set()
    ui_events = []

    ui_noop_stubs = (
        (0x03063fa8, 0x03063f7a, 0x03064232, 0x03064de2,
         0x03064532, 0x030649dc, 0x03065aa6)
        if is_v300
        else (0x03063cf8, 0x03063cca, 0x03063f82, 0x03064b26,
              0x03064282, 0x0306471e, 0x030657c0)
    )
    for addr in ui_noop_stubs:
        stub(addr)

    fn_ui_draw_reel = 0x03065268 if is_v300 else 0x03064fac
    fn_ui_draw_icon = 0x030652de if is_v300 else 0x03065022
    fn_ui_set_flag = 0x03068c44 if is_v310 else (0x03068c18 if is_v300 else 0x0306891c)
    fn_ui_check_clear = 0x03068c60 if is_v310 else (0x03068c34 if is_v300 else 0x03068938)
    fn_usb_win_paint = 0x030820ce if is_v310 else (0x030820a2 if is_v300 else 0x03081b56)
    charging_pc_str = 0xeb if is_v300 else 0x176

    stub(fn_ui_draw_reel, lambda: ui_events.append(("reel", r(0), r(1), r(2))))
    stub(fn_ui_draw_icon, lambda: ui_events.append(("icon", r(0), r(1), r(2))))
    stub(fn_ui_set_flag, lambda: ui_flags.add(r(0)))
    def check_and_clear_msg():
        flag = r(0)
        present = flag in ui_flags
        ui_flags.discard(flag)
        set_r(0, int(present))
    stub(fn_ui_check_clear, check_and_clear_msg)
    stub(profile.fn_ui_check_flag, lambda: set_r(0, int(r(0) in ui_flags)))
    stub(profile.fn_ui_fill_rect, lambda: ui_events.append((
        "clear", r(0), r(1), r(2), r(3), word(cpu.reg_read(UC_ARM_REG_SP)),
    )))
    stub(profile.fn_ui_draw_loc_text, lambda: ui_events.append((
        "loc", r(0), r(1), r(2), r(3),
        word(cpu.reg_read(UC_ARM_REG_SP)),
        word(cpu.reg_read(UC_ARM_REG_SP) + 4),
        half(0x030228d4), half(0x030228d6),
    )))

    def observe_custom_text():
        rect = unpack("<4H", read(r(0), 8))
        clip = unpack("<4H", read(r(1), 8))
        raw = read(r(2), 64)
        end_idx = next(i for i in range(0, len(raw), 2) if raw[i:i + 2] == b"\x00\x00")
        text = raw[:end_idx].decode("utf-16-le")
        ui_events.append((
            "text", rect, clip, text, r(3),
            read(0x03022846, 1)[0], half(0x030228d4), half(0x030228d6),
        ))

    stub(profile.fn_ui_draw_utf16_text, observe_custom_text)
    cpu.ctl_flush_tb()

    def setup_ui_env(dac_mode=1, theme=0, fg=0xFFFF, bg=0x528A):
        cpu.mem_write(0x0302234c + 0x35b, bytes([dac_mode]))
        cpu.mem_write(0x0302234c + 0x357, b"\x01")
        cpu.mem_write(0x0302234c + 0x349, bytes([theme]))
        cpu.mem_write(0x0302234c + 0x12, b"\x3c")
        cpu.mem_write(0x030222e8, pack("<H", fg))
        cpu.mem_write(0x030222ec, pack("<H", bg))
        cpu.mem_write(0x030228d4, pack("<HH", 0x1234, 0x5678))
        cpu.mem_write(0x03022846, b"\x00")
        put(0x03047694, 0)

    all_ui_clears = set()

    def run_ui_tick(tick):
        put(0x03022330, tick)
        ui_events.clear()
        execute(fn_usb_win_paint)
        # ECHO MINI's physical panel/framebuffer is 480 x 163: no draw may exceed it.
        for e in ui_events:
            if e[0] == "clear":
                assert 0 <= e[1] <= e[3] <= 479 and 0 <= e[2] <= e[4] <= 162, e
                all_ui_clears.add(e[1:5])
            elif e[0] == "text":
                x1, y1, x2, y2 = e[1]
                assert x1 <= x2 <= 479 and y1 <= y2 <= 162, e
        return list(ui_events)

    TOP_RECT = (0x64, 6, 0x16c, 0x15) if features else (0x70, 6, 0x177, 0x15)
    IDLE_TEXT = "USB DAC  L|FLL"

    def top_label(label, status="L|FLL"):
        return f"{label}  {status}" if features else label

    def is_idle_draw(e):
        if features:
            return e[0] == "text" and e[1] == TOP_RECT and e[3] == IDLE_TEXT
        return e == ("loc", 0x70, 6, 0x108, 0x10, 2, 0xe3, 0xFFFF, 0x528A)

    def top_draw(e):
        # VU meter rects (x >= 414) refresh independently of the top bar.
        return e[0] in ("loc", "text") or (e[0] == "clear" and e[1] < 414)

    # 1. Initial idle full redraw -> draws 0xE3 ("USB音频解码"); subsequent idle tick draws nothing.
    setup_ui_env(dac_mode=1, fg=0xFFFF, bg=0x528A)
    put(STATE, 0)
    put(STATE + 0x38, 0)
    put(MUSIC + 8, 0)
    put(MUSIC + 0x9c, 0)
    put(0x0302f700, 0, 0, 0)
    if features:
        cpu.mem_write(0x0302f700, bytes(44))
        cpu.mem_write(0x0302234c + 0x354, b"\x00\x00")
    ui_flags.clear()
    ui_flags.add(0x26)
    ev = run_ui_tick(100)
    ui_flags.discard(0x26)
    assert ("clear", 0x64, 6, 0x16c, 0x16, 0x528A) in ev, ev
    assert any(is_idle_draw(e) for e in ev), ev
    if not features:
        assert not any(e[0] == "text" and e[1][1] < 50 for e in ev), ev
    assert half(0x030228d4) == 0x1234 and half(0x030228d6) == 0x5678
    ev2 = run_ui_tick(101)
    assert not any(top_draw(e) for e in ev2), ev2

    # 2. All 15 HS and 6 FS formats while playing.
    expected_formats = [
        (16, 44100, "16bit / 44.1kHz"),
        (16, 48000, "16bit / 48kHz"),
        (16, 88200, "16bit / 88.2kHz"),
        (16, 96000, "16bit / 96kHz"),
        (16, 192000, "16bit / 192kHz"),
        (24, 44100, "24bit / 44.1kHz"),
        (24, 48000, "24bit / 48kHz"),
        (24, 88200, "24bit / 88.2kHz"),
        (24, 96000, "24bit / 96kHz"),
        (24, 192000, "24bit / 192kHz"),
        (32, 44100, "32bit / 44.1kHz"),
        (32, 48000, "32bit / 48kHz"),
        (32, 88200, "32bit / 88.2kHz"),
        (32, 96000, "32bit / 96kHz"),
        (32, 192000, "32bit / 192kHz"),
    ]
    put(STATE, 1)
    put(STATE + 0x38, 1)
    tick_num = 200
    for bits, rate, label in expected_formats:
        put(MUSIC + 8, rate)
        put(MUSIC + 0x9c, bits)
        ev = run_ui_tick(tick_num)
        assert ("clear", 0x64, 6, 0x16c, 0x16, 0x528A) in ev, (bits, rate, ev)
        assert (
            "text",
            TOP_RECT,
            TOP_RECT,
            top_label(label),
            2,
            1,
            0xFFFF,
            0x528A,
        ) in ev, (bits, rate, ev)
        assert any(e[0] == "reel" for e in ev), (bits, rate, ev)
        tick_num += 1
        ev_same = run_ui_tick(tick_num)
        assert not any(top_draw(e) for e in ev_same), ev_same
        tick_num += 9

    # 3. Brief silence hold (< 100 ticks) then expire at 100 ticks -> revert to 0xE3.
    put(STATE, 1)
    put(STATE + 0x38, 1)
    put(MUSIC + 8, 192000)
    put(MUSIC + 0x9c, 32)
    run_ui_tick(1000)
    put(STATE + 0x38, 0)
    ev_hold = run_ui_tick(1050)
    assert not any(top_draw(e) for e in ev_hold), ev_hold
    ev_expire = run_ui_tick(1100)
    assert ("clear", 0x64, 6, 0x16c, 0x16, 0x528A) in ev_expire, ev_expire
    assert any(is_idle_draw(e) for e in ev_expire), ev_expire

    # 4. Immediate revert to 0xE3 when STATE[0] transitions to 3, 2, or 0.
    for stop_state in (3, 2, 0):
        put(STATE, 1)
        put(STATE + 0x38, 1)
        run_ui_tick(1200)
        put(STATE, stop_state)
        put(STATE + 0x38, 0)
        ev_stop = run_ui_tick(1201)
        assert any(is_idle_draw(e) for e in ev_stop), (stop_state, ev_stop)

    # 5. Volume overlay active -> draws 0xE6 ("UAC音量") and invalidates cache;
    #    closing overlay restores "32bit / 192kHz" (both without and with 0x26).
    put(STATE, 1)
    put(STATE + 0x38, 1)
    run_ui_tick(1300)
    ui_flags.add(1)
    ui_flags.add(0x26)
    ev_vol = run_ui_tick(1301)
    ui_flags.discard(0x26)
    assert any(e[0] == "loc" and e[6] == 0xe6 for e in ev_vol), ev_vol
    assert not any(e[0] == "text" for e in ev_vol), ev_vol
    assert word(0x0302f700) == 0xFFFFFFFF
    ui_flags.discard(1)
    ev_after_vol = run_ui_tick(1302)
    assert ("clear", 0x64, 6, 0x16c, 0x16, 0x528A) in ev_after_vol, ev_after_vol
    assert any(e[0] == "text" and e[3] == top_label("32bit / 192kHz") for e in ev_after_vol), ev_after_vol

    # With 0x26 full redraw flag while playing: draws "32bit / 192kHz" directly once (never flashes 0xE3)
    # and preserves LCD_CTX fg/bg for the subsequent charging-mode text.
    ui_flags.add(0x26)
    ev_full = run_ui_tick(1310)
    ui_flags.discard(0x26)
    assert ev_full.count(("clear", 0x64, 6, 0x16c, 0x16, 0x528A)) == 1, ev_full
    assert [e for e in ev_full if e[0] == "text" and e[1][1] < 50][0][3] == top_label("32bit / 192kHz"), ev_full
    assert not any(e[0] == "loc" and e[6] == 0xe3 for e in ev_full), ev_full
    charging_ev = [e for e in ev_full if e[0] == "loc" and e[6] == charging_pc_str]
    assert len(charging_ev) == 1 and charging_ev[0][7:9] == (0xFFFF, 0x528A), charging_ev

    if is_v300:
        # 5b. V3.0.0 UAC Charging Mode overlay (flag 0x89): draws 0xE9 ("UAC充电模式") and
        #     invalidates DISPLAY_CACHE; closing overlay restores "32bit / 192kHz".
        ui_flags.add(0x89)
        ui_flags.add(0x26)
        ev_chg = run_ui_tick(1320)
        ui_flags.discard(0x26)
        assert any(e[0] == "loc" and e[6] == 0xe9 for e in ev_chg), ev_chg
        assert not any(e[0] == "text" for e in ev_chg), ev_chg
        assert word(0x0302f700) == 0xFFFFFFFF
        ui_flags.discard(0x89)
        ev_after_chg = run_ui_tick(1321)
        assert ("clear", 0x64, 6, 0x16c, 0x16, 0x528A) in ev_after_chg, ev_after_chg
        assert any(e[0] == "text" and e[3] == top_label("32bit / 192kHz") for e in ev_after_chg), ev_after_chg

        # 5c. V3.0.0 Stellar Green theme (theme=2): full redraw + reel animation without top-bar flicker.
        setup_ui_env(dac_mode=1, theme=2, fg=0xFFFF, bg=0x11E6)
        ui_flags.add(0x26)
        ev_green = run_ui_tick(1330)
        ui_flags.discard(0x26)
        assert ev_green.count(("clear", 0x64, 6, 0x16c, 0x16, 0x11E6)) == 1, ev_green
        assert any(e[0] == "text" and e[3] == top_label("32bit / 192kHz") and e[6:8] == (0xFFFF, 0x11E6) for e in ev_green), ev_green
        assert any(e[0] == "loc" and e[6] == 0xeb and e[2] == 0x28 for e in ev_green), ev_green
        assert any(e[0] == "reel" and e[3] == 0x3d for e in ev_green), ev_green
        ev_green_next = run_ui_tick(1340)
        assert not any(top_draw(e) for e in ev_green_next), ev_green_next
        assert any(e[0] == "reel" and e[3] == 0x3d for e in ev_green_next), ev_green_next
        # 5d. Black theme (theme=1) full redraw also stays inside 480 x 163.
        setup_ui_env(dac_mode=1, theme=1, fg=0xFFFF, bg=0x2945)
        ui_flags.add(0x26)
        run_ui_tick(1350)
        ui_flags.discard(0x26)

    # 6. Non-DAC USB Data mode -> does not touch DISPLAY_CACHE or draw format text.
    put(0x0302f700, 0x11223344)
    setup_ui_env(dac_mode=0)
    ui_flags.add(0x26)
    ev_data = run_ui_tick(1400)
    assert word(0x0302f700) == 0x11223344
    assert not any(e[0] == "text" for e in ev_data), ev_data
    print("Module 9 USB DAC top-bar format display verification passed across all 15 formats and UI transitions.", flush=True)

if features:
    # 0218 / 0318 Tier-2 feature verification:
    # 1. Non-blocking HID media remote (Play/Pause, Next, Prev) + 1 s HUD toast
    # 2. Live CS43198 High/Low Gain toggle (long-press PLAY 0x20000040)
    # 3. Live 6-mode Digital Filter + 192 kHz Wideband Flatness (long-press MENU
    #    0x20000002) with datasheet PDN_HP mute/unmute sequencing and automatic
    #    rate-switch engage/disengage in clock_switch
    # 4. Real-time 31-step logarithmic stereo VU sampler + delta rendering + ballistics
    hid_calls = []
    dac_ops = []
    pdn_reg_value = 0x05
    injected_key = 0

    stub(m11(0x0307fcb4), lambda: hid_calls.append(r(0)))
    stub(profile.fn_get_key, lambda: set_r(0, injected_key))
    stub(profile.fn_dac_set_gain, lambda: dac_ops.append(("gain", read(0x0302234c + 0x355, 1)[0])))
    stub(profile.fn_dac_set_filter, lambda: dac_ops.append(("filter", r(0))))
    def stub_i2c_read():
        reg = r(0)
        ptr = r(1)
        cpu.mem_write(ptr, bytes([pdn_reg_value, 0x00]))
        dac_ops.append(("i2c_read", reg))
    stub(profile.fn_dac_i2c_read, stub_i2c_read)
    stub(profile.fn_dac_i2c_write, lambda: dac_ops.append(("i2c_write", r(0), r(1))))
    cpu.ctl_flush_tb()

    def hud_texts(ev):
        return [e[3] for e in ev if e[0] == "text" and e[1] == TOP_RECT]

    def st(status, fmt="32bit / 192kHz"):
        return f"{fmt}  {status}"

    # Reset feature state cleanly
    cpu.mem_write(0x0302f700, bytes(44))
    setup_ui_env(dac_mode=1, theme=0, fg=0xFFFF, bg=0x528A)
    cpu.mem_write(0x0302234c + 0x354, b"\x00")
    cpu.mem_write(0x0302234c + 0x355, b"\x00")
    put(STATE, 1)
    put(STATE + 0x38, 1)
    put(MUSIC + 8, 192000)
    put(MUSIC + 0x9c, 32)
    cpu.mem_write(STATE + 4, b"\x01")
    ui_flags.clear()
    ui_flags.add(0x26)
    ev0 = run_ui_tick(5000)
    ui_flags.discard(0x26)
    assert hud_texts(ev0) == [st("L|FLL")], ev0

    # --- F1: Non-blocking HID Play/Pause, Next, Previous + 1 s HUD toast ---
    for key_code, expected_cmd, expected_toast in (
        (0x40000040, 3, ">|| PLAY"),
        (0x40000004, 4, ">> NEXT"),
        (0x40000008, 5, "<< PREV"),
    ):
        hid_calls.clear()
        put(0x03022330, 5000)
        execute(m11(0x030802ce), key_code)
        assert hid_calls == [expected_cmd], (key_code, hid_calls)
        assert read(0x0302f700 + 32, 2) == bytes([1, expected_cmd])
        assert word(0x0302f700 + 36) == 5003
        # Poll before 30 ms (tick 5002): must NOT release yet
        put(0x03022330, 5002)
        poll()
        assert hid_calls == [expected_cmd], hid_calls
        # Poll at 30 ms (tick 5003): sends release (cmd 8) and clears pending
        put(0x03022330, 5003)
        poll()
        assert hid_calls == [expected_cmd, 8], hid_calls
        assert read(0x0302f700 + 32, 1) == b"\x00"
        # HUD shows transient toast
        ev_toast = run_ui_tick(5005)
        assert hud_texts(ev_toast) == [expected_toast], ev_toast
        # Toast expires at +100 ticks (1.0 s) and reverts to status
        ev_revert = run_ui_tick(5100)
        assert hud_texts(ev_revert) == [st("L|FLL")], ev_revert

    # --- F2: Live Gain toggle (long-press PLAY 0x20000040) ---
    ui_key_hook_addr = profile.ui_extension_base + 12
    ui_sync_wbf_addr = profile.ui_extension_base + 16
    ui_vu_sampler_addr = profile.ui_extension_base + 20

    dac_ops.clear()
    injected_key = 0x20000040
    assert execute(ui_key_hook_addr) == 0
    assert read(0x0302234c + 0x355, 1) == b"\x01"
    assert dac_ops == [("gain", 1)], dac_ops
    assert hud_texts(run_ui_tick(5200)) == [st("H|FLL")]

    dac_ops.clear()
    assert execute(ui_key_hook_addr) == 0
    assert read(0x0302234c + 0x355, 1) == b"\x00"
    assert dac_ops == [("gain", 0)], dac_ops
    assert hud_texts(run_ui_tick(5205)) == [st("L|FLL")]

    # Overlay / non-DAC guard: key passes through untouched
    ui_flags.add(1)
    assert execute(ui_key_hook_addr) == 0x20000040
    ui_flags.discard(1)
    if is_v300:
        ui_flags.add(0x89)
        assert execute(ui_key_hook_addr) == 0x20000040
        ui_flags.discard(0x89)
    setup_ui_env(dac_mode=0)
    assert execute(ui_key_hook_addr) == 0x20000040
    setup_ui_env(dac_mode=1)

    # --- F3: Live 6-mode Digital Filter + 192 kHz WBF PDN_HP sequence ---
    injected_key = 0x20000002
    for expected_idx, expected_label in (
        (1, st("L|FLN")),
        (2, st("L|SLL")),
        (3, st("L|SLN")),
        (4, st("L|NOS")),
    ):
        dac_ops.clear()
        events.clear()
        assert execute(ui_key_hook_addr) == 0
        assert dac_ops == [("filter", expected_idx)], (expected_idx, dac_ops)
        assert read(0x0302234c + 0x354, 1) == bytes([expected_idx])
        assert hud_texts(run_ui_tick(5300 + expected_idx * 10)) == [expected_label]

    # Mode 5 at 192 kHz -> engages PCM_WBF_EN (0x06) under real CS43198 mute + PDN_HP=1
    dac_ops.clear()
    events.clear()
    assert execute(ui_key_hook_addr) == 0
    assert events == [("dac_vol", 0), ("delay", 1), ("dac_vol", 0x3c)], events
    assert dac_ops == [
        ("i2c_write", 0x90001, 0xFF),
        ("i2c_write", 0x90002, 0xFF),
        ("i2c_read", 0x20000),
        ("i2c_write", 0x20000, pdn_reg_value | 0x10),
        ("i2c_write", 0x90000, 0x06),
        ("i2c_write", 0x20000, pdn_reg_value & ~0x10),
        ("i2c_write", 0x90001, 60),
        ("i2c_write", 0x90002, 60),
    ], dac_ops
    assert read(0x0302f700 + 28, 3) == bytes([5, 4, 1])  # mode=5, fallback=4 (NOS), wbf_active=1
    assert read(0x0302234c + 0x354, 1) == b"\x04"       # stock cfg keeps fallback NOS
    assert hud_texts(run_ui_tick(5400)) == [st("L|WBF")]

    # Automatic rate-switch away from 192 kHz (48 kHz) -> disengages WBF to NOS (0x22)
    put(MUSIC + 8, 48000)
    dac_ops.clear()
    events.clear()
    execute(ui_sync_wbf_addr)
    assert events == [("delay", 1)], events  # clock_switch owns mute/unmute
    assert dac_ops == [
        ("i2c_read", 0x20000),
        ("i2c_write", 0x20000, pdn_reg_value | 0x10),
        ("i2c_write", 0x90000, 0x22),
        ("i2c_write", 0x20000, pdn_reg_value & ~0x10),
    ], dac_ops
    assert read(0x0302f700 + 28, 3) == bytes([5, 4, 0])
    assert hud_texts(run_ui_tick(5410)) == [st("L|WBF-", "32bit / 48kHz")]

    # Automatic rate-switch back to 192 kHz -> re-engages WBF (0x06)
    put(MUSIC + 8, 192000)
    dac_ops.clear()
    events.clear()
    execute(ui_sync_wbf_addr)
    assert events == [("delay", 1)], events
    assert dac_ops == [
        ("i2c_read", 0x20000),
        ("i2c_write", 0x20000, pdn_reg_value | 0x10),
        ("i2c_write", 0x90000, 0x06),
        ("i2c_write", 0x20000, pdn_reg_value & ~0x10),
    ], dac_ops
    assert read(0x0302f700 + 28, 3) == bytes([5, 4, 1])
    assert hud_texts(run_ui_tick(5420)) == [st("L|WBF")]

    # Mode 5 -> wrap to Mode 0 (FLN): safely clears WBF under real CS43198 mute + PDN_HP=1
    dac_ops.clear()
    events.clear()
    assert execute(ui_key_hook_addr) == 0
    assert events == [("dac_vol", 0), ("delay", 1), ("dac_vol", 0x3c)], events
    assert dac_ops == [
        ("i2c_write", 0x90001, 0xFF),
        ("i2c_write", 0x90002, 0xFF),
        ("i2c_read", 0x20000),
        ("i2c_write", 0x20000, pdn_reg_value | 0x10),
        ("i2c_write", 0x90000, 0x02),
        ("i2c_write", 0x20000, pdn_reg_value & ~0x10),
        ("i2c_write", 0x90001, 60),
        ("i2c_write", 0x90002, 60),
    ], dac_ops
    assert read(0x0302f700 + 28, 3) == bytes([0, 0, 0])
    assert hud_texts(run_ui_tick(5430)) == [st("L|FLL")]

    # --- F4: Stereo VU sampler + 22-step vertical bars drawing + smooth delta decay ---
    vu_buf = DMA_BUFFER
    # Silent buffer -> 0
    cpu.mem_write(vu_buf, bytes(0x1000))
    execute(ui_vu_sampler_addr, vu_buf, 0x1000)
    assert word(0x0302f700 + 16) == 0

    # Asymmetric stereo: L = 0 dBFS (0x7FFF0000 -> lv 22), R = -18 dBFS (0x10000000 -> lv 15)
    stereo_block = pack("<ii", 0x7FFF0000, 0x10000000) * 512
    cpu.mem_write(vu_buf, stereo_block)
    execute(ui_vu_sampler_addr, vu_buf, 0x1000)
    peaks = word(0x0302f700 + 16)
    assert (peaks & 0xFFFF, peaks >> 16) == (22, 15), hex(peaks)

    # Full UI redraw draws right-faceplate VU bezel + L/R base markers + 44 vertical segments
    ui_flags.add(0x26)
    ev_vu = run_ui_tick(6000)
    ui_flags.discard(0x26)
    assert ("clear", 414, 34, 443, 129, 0x0841) in ev_vu
    assert ("clear", 418, 125, 426, 126, 0xBDF7) in ev_vu
    assert ("clear", 431, 125, 439, 126, 0xBDF7) in ev_vu
    l_segs = [e for e in ev_vu if e[0] == "clear" and e[1] == 418 and e[4] - e[2] == 2]
    r_segs = [e for e in ev_vu if e[0] == "clear" and e[1] == 431 and e[4] - e[2] == 2]
    assert len(l_segs) == 22 and len(r_segs) == 22
    assert all(e[3] == e[1] + 8 and 37 <= e[2] and e[4] <= 123 for e in l_segs + r_segs)
    assert sum(1 for e in l_segs if e[5] == 0x07E0) == 14
    assert sum(1 for e in l_segs if e[5] == 0xFFE0) == 5
    assert sum(1 for e in l_segs if e[5] == 0xF800) == 3
    assert sum(1 for e in r_segs if e[5] == 0x07E0) == 14
    assert sum(1 for e in r_segs if e[5] == 0xFFE0) == 1
    assert sum(1 for e in r_segs if e[5] == 0x2104) == 7

    # Rate-limit (< 3 ticks): 0 VU segment writes
    put(STATE + 0x38, 0)
    ev_skip = run_ui_tick(6001)
    assert not any(e[0] == "clear" and e[1] in (418, 431) for e in ev_skip), ev_skip

    # At +3 ticks with silence: smooth decay by -1 (22->21, 15->14), ONLY 2 delta rects drawn!
    ev_decay = run_ui_tick(6003)
    vu_deltas = [e for e in ev_decay if e[0] == "clear" and e[1] in (418, 431)]
    assert len(vu_deltas) == 2 and all(e[5] == 0x2104 for e in vu_deltas), vu_deltas
    disp = word(0x0302f700 + 20)
    assert (disp & 0xFFFF, disp >> 16) == (21, 14), hex(disp)

    # Volume overlay invalidates both HUD_CACHE (+12) and VU_DISP_LR (+20)
    ui_flags.add(1)
    ui_flags.add(0x26)
    run_ui_tick(6010)
    ui_flags.discard(0x26)
    assert word(0x0302f700 + 12) == 0xFFFFFFFF
    assert word(0x0302f700 + 20) == 0xFFFFFFFF
    ui_flags.discard(1)

    # 44.1/48 kHz DMA completion (stock low-rate path) also feeds the VU sampler
    # from the DMA half that just finished playing.
    put(MUSIC + 8, 48000)
    put(STATE + 0x3c, 0)
    cpu.mem_write(DMA_BUFFER, bytes(DMA_HALF_SIZE))
    cpu.mem_write(DMA_BUFFER + DMA_HALF_SIZE, pack("<ii", 0x7FFF0000, 0x10000000) * (DMA_HALF_SIZE // 8))
    put(0x0302f700 + 16, 0)
    cpu.mem_write(STATE + 6, pack("<HH", 4, 3))
    execute(m11(0x0307fede))
    peaks48 = word(0x0302f700 + 16)
    assert (peaks48 & 0xFFFF, peaks48 >> 16) == (22, 15), hex(peaks48)
    cpu.mem_write(STATE + 6, bytes(4))
    put(MUSIC + 8, 192000)
    print("0218/0318 HID remote, live gain/6-filter+192kHz WBF, bottom HUD, and stereo VU meter verification passed.", flush=True)

if smooth:
    assert is_v300
    # 0319 V3.0.0 smoothness & power-aware responsiveness verification:
    # A. KeyScan 2x rate (10 ms period), ~440 ms long-press (0x16), 80 ms repeat,
    #    and preserved ~2.0 s power-off hold (0x66).
    v3 = profile.v3
    assert word(0x030046E0) == 1
    # FREQ entry 12 must stay 100% stock (w5/w6 are PLL/PCLK divider inputs).
    assert unpack_from("<7I", read(v3.freq_table + 12 * 28, 28), 0) == (
        12, 200_000_000, 150_000_000, 150_000_000, 75_000_000, 300_000_000, 300_000_000
    )
    # Stock FB_SetWindow y2 clamp fixed: cmp.w r3, #0xa3 (was #0x1e0).
    assert read(0x0306547E, 4) == bytes.fromhex("b3f1a30f")

    # Test real V3 KeyScan (0x03061F02) with stubbed ADC reader (0x03061E5A).
    sim_adc_key = 0
    def stub_key_adc():
        put(0x03022254 + 0x40, sim_adc_key)
        set_r(0, 0)
    stub(0x03061E5A, stub_key_adc)
    cpu.ctl_flush_tb()

    def reset_key_state():
        put(0x030222AC, 0)
        put(0x03022254 + 0x3c, 0, 0, 0, 0, 0xFFFFFFFF, 0)
        ui_flags.discard(0x1D)

    def scan_once(key_val):
        global sim_adc_key
        sim_adc_key = key_val
        put(0x030222AC, word(0x030222AC) & ~1)
        execute(0x03061F02)
        fired = (word(0x030222AC) & 1) != 0
        return word(0x03022254 + 0x3c) if fired else None

    # Normal key (PLAY = 0x40): DOWN at scan 2, LONG at scan 22, REPEAT at scan 26, LONG_UP on release.
    reset_key_state()
    assert scan_once(0x40) is None
    assert scan_once(0x40) == 0x10000040
    for _ in range(19):
        assert scan_once(0x40) is None
    assert scan_once(0x40) == 0x20000040  # scan 22 (0x16)
    for _ in range(3):
        assert scan_once(0x40) is None
    assert scan_once(0x40) == 0x30000040  # scan 26 (22 + 4)
    assert scan_once(0) == 0x50000040     # LONG_UP on release

    # POWER key (0x01): must NOT trigger power-off (flag 0x1D) at old 51 scans; triggers at 102 (0x66).
    reset_key_state()
    for n in range(1, 102):
        scan_once(1)
        assert 0x1D not in ui_flags, f"Premature power-off at scan {n}"
    scan_once(1)  # scan 102 (0x66)
    assert 0x1D in ui_flags

    # B. Power-aware interactive CPU boost (ui_input_boost_hook @ 0x03068A40).
    boost_ops = []
    def mock_freq_enter():
        mod = r(0)
        boost_ops.append(("enter", mod))
        put(0x03022DF8, word(0x03022DF8) | (1 << mod))
        set_r(0, 0)
    def mock_freq_exit():
        mod = r(0)
        boost_ops.append(("exit", mod))
        put(0x03022DF8, word(0x03022DF8) & ~(1 << mod))
        set_r(0, 0)
    stub(v3.fn_freq_enter, mock_freq_enter)
    stub(v3.fn_freq_exit, mock_freq_exit)
    cpu.ctl_flush_tb()

    try:
        cpu.mem_map(0x50010000, 0x1000)
    except Exception:
        pass

    def call_boost(tick, last_key_tick, key_flag=0, screen_off=0, freq_mask=None, arm_hz=96_000_000, vbus=0):
        put(0x500100E8, vbus)
        put(0x03022330, tick)
        put(0x03022254 + 0x5c, last_key_tick)
        cpu.mem_write(0x030222AC, bytes([key_flag]))
        cpu.mem_write(0x030229EC, bytes([screen_off]))
        if freq_mask is not None:
            put(0x03022DF8, freq_mask)
        put(0x0300558C + 0x18, arm_hz)
        cpu.reg_write(UC_ARM_REG_R6, 0x03022254)
        # sb = r9 = 0x03022330
        from unicorn.arm_const import UC_ARM_REG_R9
        cpu.reg_write(UC_ARM_REG_R9, 0x03022330)
        ret = execute(v3.boost_slot)
        assert ret == tick

    # 1. Idle > 1 s at 96 MHz -> no boost
    boost_ops.clear()
    call_boost(tick=500, last_key_tick=100, key_flag=0, screen_off=0, freq_mask=0, arm_hz=96_000_000)
    assert boost_ops == []
    # 2. Key press arrives at 96 MHz -> enters mod 12 (200 MHz / 150 MHz)
    call_boost(tick=500, last_key_tick=100, key_flag=1, screen_off=0, arm_hz=96_000_000)
    assert boost_ops == [("enter", 12)]
    # 3. Within 1.0 s window -> stays boosted with 0 calls
    boost_ops.clear()
    call_boost(tick=550, last_key_tick=500, key_flag=0, screen_off=0, arm_hz=200_000_000)
    assert boost_ops == []
    # 4. After 1.0 s (100 ticks) idle -> exits mod 12 back to stock 96 MHz
    call_boost(tick=600, last_key_tick=500, key_flag=0, screen_off=0, arm_hz=200_000_000)
    assert boost_ops == [("exit", 12)]
    # 5. Boost active + screen turns OFF -> immediately exits mod 12 (0% standby drain)
    boost_ops.clear()
    call_boost(tick=700, last_key_tick=700, key_flag=1, screen_off=0, freq_mask=0, arm_hz=96_000_000)
    assert boost_ops == [("enter", 12)]
    boost_ops.clear()
    call_boost(tick=705, last_key_tick=700, key_flag=0, screen_off=1, arm_hz=200_000_000)
    assert boost_ops == [("exit", 12)]
    # 6. USB mode (bit 3) or heavy codec (>= 180 MHz) -> never enters boost
    boost_ops.clear()
    call_boost(tick=800, last_key_tick=800, key_flag=1, screen_off=0, freq_mask=8, arm_hz=96_000_000)
    call_boost(tick=800, last_key_tick=800, key_flag=1, screen_off=0, freq_mask=0, arm_hz=300_000_000)
    assert boost_ops == []
    # 7. USB cable plugged in (VBUS bit 1) while boosted before Mod 10 starts -> exits once,
    #    then never re-enters while VBUS is present.
    call_boost(tick=900, last_key_tick=900, key_flag=1, screen_off=0, freq_mask=0x1000, arm_hz=200_000_000, vbus=2)
    assert boost_ops == [("exit", 12)]
    boost_ops.clear()
    call_boost(tick=901, last_key_tick=901, key_flag=1, screen_off=0, freq_mask=0, arm_hz=96_000_000, vbus=2)
    assert boost_ops == []
    # 8. USB/UAC active (FREQ bit 3 or 4): ZERO SetSysFreq calls even if bit 12 is set,
    #    idle timeout elapsed, or screen is off.
    for mask in (0x1008, 0x1010, 0x0008, 0x0018):
        for key_flag, last, scr in ((1, 1000, 0), (0, 0, 0), (0, 0, 1)):
            call_boost(tick=1000, last_key_tick=last, key_flag=key_flag, screen_off=scr,
                       freq_mask=mask, arm_hz=200_000_000, vbus=2)
            call_boost(tick=1000, last_key_tick=last, key_flag=key_flag, screen_off=scr,
                       freq_mask=mask, arm_hz=200_000_000, vbus=0)
    assert boost_ops == []

    # 9. (0324+) Live local audio DMA guard: while AudioDmaRun (0x03022A30) != 0,
    #    ZERO SetSysFreq calls even during 44.1 kHz FLAC (A_cal = 80 MHz < 180 MHz)
    #    when keys are pressed, preventing DmaSuspend(ch=5) + SysPLL re-lock clicks!
    if gapless_v4:
        put(0x03022A30, 1)
        boost_ops.clear()
        for key_flag, last, scr in ((1, 1100, 0), (0, 0, 0), (0, 0, 1)):
            call_boost(tick=1100, last_key_tick=last, key_flag=key_flag, screen_off=scr,
                       freq_mask=0x4000, arm_hz=80_000_000, vbus=0)
        assert boost_ops == [], boost_ops
        put(0x03022A30, 0)
        call_boost(tick=1105, last_key_tick=1105, key_flag=1, screen_off=0,
                   freq_mask=0, arm_hz=96_000_000, vbus=0)
        assert boost_ops == [("enter", 12)], boost_ops
        boost_ops.clear()
        call_boost(tick=1205, last_key_tick=1105, key_flag=0, screen_off=0,
                   freq_mask=0x1000, arm_hz=200_000_000, vbus=0)
        assert boost_ops == [("exit", 12)], boost_ops

    # D. Single-window UI_FILL_RECT (0x030644E8) & FB_FillRect (0x03065A00 / 0x03065A42).
    # Use a fresh Unicorn CPU with unstubbed V3 MOD0 so real UI_FILL_RECT + FB_SetWindow + FB_SendData run.
    uc_fb = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc_fb.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M3)
    uc_fb.mem_map(0x03000000, 0x100000)
    uc_fb.mem_write(0x03050000, image[0x297CC:0x297CC + mod00_code_size])
    uc_fb.mem_write(v3.lcd_vtable + 0x28, pack("<II", 0x0306535D, 0x0306540D))
    uc_fb.mem_write(0x030229C0, pack("<HHIIII", 0, 0xA3, 0, 0, 0, 0))
    uc_fb.mem_write(0x030228D4, pack("<H", 0x07E0))
    win_calls = []
    px_calls = [0]
    uc_fb.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: win_calls.append(
        (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
         uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3))
    ), begin=0x0306540C, end=0x0306540C)
    uc_fb.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: px_calls.__setitem__(0, px_calls[0] + 1),
                   begin=0x0306535C, end=0x0306535C)

    def run_fb(entry, *args, stack_word=None):
        for reg, val in zip(REGS, args):
            uc_fb.reg_write(reg, val)
        uc_fb.reg_write(UC_ARM_REG_SP, SP)
        uc_fb.reg_write(UC_ARM_REG_LR, END | 1)
        if stack_word is not None:
            uc_fb.mem_write(SP, pack("<I", stack_word))
        uc_fb.emu_start(entry | 1, END, count=20_000_000)
        assert uc_fb.reg_read(UC_ARM_REG_PC) == END
        assert uc_fb.reg_read(UC_ARM_REG_SP) == SP

    # 1. UI_FILL_RECT(10, 20, 29, 39, 0xF800) -> 1 SetWindow call (not 20!), 400 pixels written accurately.
    run_fb(0x030644E8, 10, 20, 29, 39, stack_word=0xF800)
    assert win_calls == [(10, 20, 29, 39)], win_calls
    assert px_calls[0] == 400, px_calls[0]
    for y in (20, 30, 39):
        row = bytes(uc_fb.mem_read(0x03005654 + y * 960 + 9 * 2, 22 * 2))
        assert unpack_from("<H", row, 0)[0] == 0x0000
        assert row[2:42] == pack("<H", 0xF800) * 20
        assert unpack_from("<H", row, 42)[0] == 0x0000
    # Empty rects -> 0 calls
    win_calls.clear(); px_calls[0] = 0
    run_fb(0x030644E8, 30, 20, 10, 39, stack_word=0xF800)
    run_fb(0x030644E8, 10, 40, 29, 20, stack_word=0xF800)
    assert win_calls == [] and px_calls[0] == 0
    # 2. FB_FillRect_FG (0x03065A00) and FB_FillRect_18A5 (0x03065A42) -> 1 SetWindow call each.
    run_fb(0x03065A00, 0, 5, 9, 14)
    assert win_calls == [(0, 5, 9, 14)] and px_calls[0] == 100
    assert bytes(uc_fb.mem_read(0x03005654 + 5 * 960, 20)) == pack("<H", 0x07E0) * 10
    win_calls.clear(); px_calls[0] = 0
    run_fb(0x03065A42, 0, 16, 9, 25)
    assert win_calls == [(0, 16, 9, 25)] and px_calls[0] == 100
    assert bytes(uc_fb.mem_read(0x03005654 + 16 * 960, 20)) == pack("<H", 0x18A5) * 10

    # E. Hardware LCD UI_FILL_RECT (0x030644E8) supports full 480x222 panel
    #    (boot clear y2=0xDE, bottom clear y1=0xB0..y2=0xDD), while FB_SetWindow
    #    (0x0306540C) still protects the 480x163 RAM framebuffer (dirty_max <= 162,
    #    zero OOB writes past 0x0307AFCF).
    if alt_24in32:
        hw_wins = []
        hw_px = [0]
        hw_set_win = 0x03003E80
        hw_write_px = 0x03003EA0
        uc_fb.mem_write(hw_set_win, pack("<HH", 0x4770, 0x4770))   # bx lr
        uc_fb.mem_write(hw_write_px, pack("<HH", 0x4770, 0x4770))  # bx lr
        uc_fb.mem_write(v3.lcd_vtable + 0x28, pack("<II", hw_write_px | 1, hw_set_win | 1))
        uc_fb.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: hw_wins.append(
            (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
             uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3))
        ), begin=hw_set_win, end=hw_set_win)
        uc_fb.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: hw_px.__setitem__(0, hw_px[0] + 1),
                       begin=hw_write_px, end=hw_write_px)

        run_fb(0x030644E8, 0, 0, 479, 0xDE, stack_word=0x0000)   # Boot full-panel clear (480x223)
        assert hw_wins == [(0, 0, 479, 0xDE)] and hw_px[0] == 480 * 223, (hw_wins, hw_px)
        hw_wins.clear(); hw_px[0] = 0
        run_fb(0x030644E8, 0, 0xB0, 600, 0xDD, stack_word=0x1234)  # Bottom clear + x2 clamp
        assert hw_wins == [(0, 0xB0, 479, 0xDD)] and hw_px[0] == 480 * (0xDD - 0xB0 + 1), (hw_wins, hw_px)
        hw_wins.clear(); hw_px[0] = 0
        run_fb(0x030644E8, 30, 20, 10, 39, stack_word=0xF800)
        run_fb(0x030644E8, 10, 40, 29, 20, stack_word=0xF800)
        assert hw_wins == [] and hw_px[0] == 0

        # Restore FB vtable & verify FB_FillRect_FG/18A5 + FB_SetWindow stay within 480x163 RAM FB.
        uc_fb.mem_write(v3.lcd_vtable + 0x28, pack("<II", 0x0306535D, 0x0306540D))

    oob_writes = []
    uc_fb.hook_add(UC_HOOK_MEM_WRITE, lambda uc, k, a, s, v, d: oob_writes.append(hex(a)),
                   begin=0x0307AFD0, end=0x0308FFFF)
    def dirty_max():
        return unpack_from("<H", bytes(uc_fb.mem_read(0x030229C0 + 4, 2)))[0]
    run_fb(0x03065A00, 0, 150, 9, 216)                         # FB_SetWindow clamps y2 -> 162
    assert dirty_max() <= 162, dirty_max()
    assert oob_writes == [], oob_writes[:8]
    # Replay every rectangle USBWinPaint issued across themes 0/1/2 through the real FB_SetWindow path.
    for x1, y1, x2, y2 in sorted(all_ui_clears):
        run_fb(0x03065A00, x1, y1, x2, y2)
        assert dirty_max() <= 162, (x1, y1, x2, y2, dirty_max())
    assert oob_writes == [], oob_writes[:8]
    assert len(all_ui_clears) >= 8, all_ui_clears
    print(f"{'0330' if rev_minor >= 0x30 else ('0329' if gapless_v9 else ('0328' if gapless_v8 else ('0327' if gapless_v7 else ('0326' if gapless_v6 else ('0325' if gapless_v5 else ('0324' if gapless_v4 else ('0323' if gapless_v3 else ('0322' if gapless_v2 else ('0321' if gapless else ('0320' if alt_24in32 else '0319'))))))))))} {profile.name} smoothness (50 Hz KeyScan, power-aware interactive CPU boost, single-window rect fill) passed.", flush=True)

if gapless:
    # Verify 0321/0322 Album Gapless Playback patches:
    #   1) Mod 78 FLAC B-core 64-bit last-frame fix (decoded == total -> play, decoded > total -> EOF)
    #   2) Mod 0 AudioDecode EOF live-DMA buffer preservation (no memset_zero / AudioStopFlag=4)
    #   3) Mod 35 (0x03092300) gapless engine (3-buf PCM FIFO, zero-SPI-load FLAC/WAV handoff, re-clock, fallbacks)
    #   4) (0322+) Mod 40 Album TrackNumber/DiscNumber sort fix + Mod 32 About version strings
    m35_cl, m35_ce, m35_len = unpack_from("<III", image, 0x208 + 35 * 32)
    assert m35_ce == 0x03092300 and 512 <= m35_len <= 0xC00, (hex(m35_ce), m35_len)
    m35_code = image[m35_cl - base + 0x200 : m35_cl - base + 0x200 + m35_len]

    m78_cl, _, m78_len = unpack_from("<III", image, 0x208 + 78 * 32)
    m78_code = image[m78_cl - base + 0x200 : m78_cl - base + 0x200 + m78_len]

    # 1. Unicorn verify Mod 78 FLAC 64-bit last-frame fix + (0325+) ParseSTREAMINFO 36-bit total_samples fix
    uc_flac = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc_flac.mem_map(0x00000000, 0x10000)
    uc_flac.mem_map(0x01000000, 0x50000)
    uc_flac.mem_write(0x00000000, m78_code)
    uc_flac.mem_write(0x01000000, m78_code)
    for dec_s, tot_s, exp_r0 in ((4096, 10000, 1), (10000, 10000, 1), (10001, 10000, 0), (0x100000000, 0x100000000, 1), (0x100000001, 0x100000000, 0)):
        uc_flac.mem_write(0x0103E950 + 0x28, pack("<Q", dec_s))
        uc_flac.mem_write(0x0103E950 + 0x18, pack("<Q", tot_s))
        uc_flac.reg_write(UC_ARM_REG_SP, 0x01040000)
        uc_flac.mem_write(0x01040000 + 0x14, pack("<5I", 0, 0, 0, 0, 0x00009FF1))
        uc_flac.emu_start(0x2888 | 1, 0x9FF0)
        assert uc_flac.reg_read(UC_ARM_REG_R0) == exp_r0, (dec_s, tot_s, exp_r0)
    if gapless_v5:
        # Test ParseSTREAMINFO (0x010029DA) across all 16 bits[7:4] nibbles + true 36-bit > 2^32!
        for tot_test in [0x00002700 + (nib << 4) + 5 for nib in range(16)] + [0x00123456, 0x03ABCDEF1, 0x0FFFFFFFF]:
            si = bytearray(34)
            si[0:4] = pack(">HH", 4096, 4096)
            v64 = (44100 << 44) | ((2 - 1) << 41) | ((16 - 1) << 36) | tot_test
            si[10:18] = pack(">Q", v64)
            uc_flac.mem_write(0x01041000, bytes(si))
            uc_flac.mem_write(0x01041100, bytes(0x60))
            uc_flac.reg_write(UC_ARM_REG_R0, 0x01041100)
            uc_flac.reg_write(UC_ARM_REG_R1, 0x01041000)
            uc_flac.reg_write(UC_ARM_REG_SP, 0x01040000)
            uc_flac.reg_write(UC_ARM_REG_LR, 0x01009FF1)
            uc_flac.emu_start(0x010029DB, 0x01009FF0)
            got_sr, got_ch, got_bps = unpack_from("<III", uc_flac.mem_read(0x01041100, 12))
            got_tot = unpack_from("<Q", uc_flac.mem_read(0x01041100 + 0x18, 8))[0]
            assert (got_sr, got_ch, got_bps, got_tot) == (44100, 2, 16, tot_test), (hex(tot_test), hex(got_tot))
    if gapless_v7 and not gapless_v8:
        # Verify Mod 78 cmd 7 8 KB open-cache fix (0x010015AA: mov.w r1, #0x18000)
        assert m78_code[0x15AA:0x15AE] == bytes.fromhex("4ff4c031"), m78_code[0x15AA:0x15AE].hex()

    # 2. Verify Mod 0 AudioDecode hooks
    m0_cl, m0_ce, m0_len = unpack_from("<III", image, 0x208)
    m0_off = m0_cl - base + 0x200
    if gapless_v8:
        # 0328+: normal EOF / AudioDMA_ISR / Mod 54 are 100% stock; ONLY CUE boundary hooks Mod 35!
        cue_stop_va = v3.audiodecode_cue_stop[0]
        assert image[m0_off + (cue_stop_va - 0x28 - m0_ce) : m0_off + (cue_stop_va - 0x22 - m0_ce)] != b"\x00\xbf" * 3
        m33_cl, m33_ce, _ = unpack_from("<III", image, 0x208 + 33 * 32)
        m33_off = m33_cl - base + 0x200
        # Verify Mod 33 AudioCueSeek +1500 ms offset NOPed
        for seek_va in v3.mod33_cue_seek:
            assert image[m33_off + (seek_va - m33_ce) : m33_off + (seek_va + 4 - m33_ce)] == b"\x00\xbf\x00\xbf"
    else:
        assert image[m0_off + (0x0306665E - m0_ce) : m0_off + (0x0306666C - m0_ce)] == b"\x00\xbf" * 7
        assert image[m0_off + (0x03066672 - m0_ce) : m0_off + (0x03066674 - m0_ce)] == b"\x00\xbf"
        assert image[m0_off + (0x03066686 - m0_ce) : m0_off + (0x03066694 - m0_ce)] == b"\x00\xbf" * 7
        assert image[m0_off + (0x0306669A - m0_ce) : m0_off + (0x0306669C - m0_ce)] == b"\x00\xbf"

    if gapless_v6:
        # 2b. Unicorn verify global Mod 0 SetSysFreq live-DMA guard:
        usf = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        usf.mem_map(0x03000000, 0x000A0000)
        usf.mem_write(m0_ce, image[m0_off : m0_off + m0_len])
        apply_calls = [0]
        apply_freq_va = 0x0306863E if is_v310 else 0x03068612
        usf.mem_write(apply_freq_va, b"\x70\x47")  # stub ApplyFreq
        usf.mem_write(0x0309FF80, b"\x70\x47")
        usf.hook_add(UC_HOOK_CODE, lambda u, a, s, d: apply_calls.__setitem__(0, apply_calls[0] + 1),
                     begin=apply_freq_va, end=apply_freq_va)
        def run_freq(va, arg):
            usf.reg_write(UC_ARM_REG_R0, arg)
            usf.reg_write(UC_ARM_REG_SP, 0x03024000)
            usf.reg_write(UC_ARM_REG_LR, 0x0309FF81)
            usf.emu_start(va | 1, 0x0309FF80)
            return usf.reg_read(UC_ARM_REG_R0)
        # Live audio DMA active (AudioDmaRun = 1): FileNext (0x23), Favorites (0x1E), MusicWin (0x1A) -> 0 ApplyFreq!
        usf.mem_write(0x03022DF8, pack("<Q", 1 << 0x0E))
        usf.mem_write(0x03022A30, pack("<I", 1))
        for fid in (0x23, 0x1E, 0x1A, 0x04):
            assert run_freq(v3.fn_freq_enter, fid) == 0  # FREQ_Enter
            assert unpack_from("<Q", usf.mem_read(0x03022DF8, 8))[0] == ((1 << 0x0E) | (1 << fid))
            assert run_freq(v3.fn_freq_exit, fid) == 0  # FREQ_Exit
            assert unpack_from("<Q", usf.mem_read(0x03022DF8, 8))[0] == (1 << 0x0E)
        assert apply_calls[0] == 0, apply_calls
        # DMA stopped (AudioDmaRun = 0): FREQ_Exit(0x0E) runs stock SetSysFreq -> calls ApplyFreq!
        usf.mem_write(0x03022A30, pack("<I", 0))
        assert run_freq(v3.fn_freq_exit, 0x0E) == 0
        assert unpack_from("<Q", usf.mem_read(0x03022DF8, 8))[0] == 0 and apply_calls[0] == 1

    # 3. Unicorn verify Mod 35 gapless engine
    gp_stubs = {
        0x0305094E: "I2S_Start", 0x03050A00: "I2S_Stop", 0x030516BE: "I2S_DevCfg",
        0x030526F8: "ScuClkGate", 0x030552EC: "memset_zero", 0x03055E98: "DMA_IsBusy",
        0x03056084: "I2S_SetRate", 0x03056F54: "IntEnable", 0x03056FB0: "IntDisable",
        0x0305705A: "IntPendClr", 0x03058C82: "FileOpenDirect", 0x03059150: "FileClose",
        0x0305B4C4: "FileGetName", 0x0305DD6C: "FileNext", 0x0306048C: "DMA_Start",
        0x0306133A: "DAC_SetRate2", 0x0306133E: "DAC_SetRate1", 0x03061488: "DAC_UnmutePrep",
        0x030614CE: "DAC_SetVol", 0x03061880: "WdtFeed", 0x03065D48: "DelayMs",
        profile.fn_pcm_expand_lj: "PcmExpandZero", 0x03068146: "TriggerDecode", v3.fn_freq_enter: "FREQ_Enter",
        v3.fn_freq_exit: "FREQ_Exit", v3.fn_send_msg: "SendMsg", v3.fn_clear_msg: "ClearMsg",
        profile.fn_ui_check_flag: "CheckMsg", v3.fn_mod_load: "ModLoad", 0x0308D24C: "EQ_SetVol",
        0x0308D290: "AudioSetFreq", 0x0308D3C0: "AudioCueSeek", 0x0308D45A: "AudioCodecOpen",
        0x0308D538: "BcoreFileSync", 0x0308D582: "CodecLoader", 0x0308DA1C: "ParseID3",
        v3.fn_audio_start: "AudioStart", 0x0308E2C0: "BcoreStop", v3.fn_audio_stop: "AudioStop", 0x0308FE20: "CodecClose",
        0x0308FF50: "CodecDecode", 0x0309067E: "EQ_LoadMod37", 0x0309068C: "EQ_Deinit",
        0x03091824: "Mod34_FileOpen", 0x030918C4: "Mod37_EQ_Init", 0x03091C32: "Mod34_FileClose",
        0x03091CAA: "Mod34_ExitFreq", 0x0305AAAA: "FileLen_Stub", 0x0305AAAE: "FileCloseFn_Stub",
    }

    if gapless_v8:
        # 3-v8. Unicorn verify 0328 Zero-Interrupt CUE Seamless Engine (Mod 35 @ 0x03092300)
        uc8 = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc8.mem_map(0x03000000, 0x000A0000)
        uc8.mem_write(m35_ce, m35_code)
        for a in gp_stubs:
            uc8.mem_write(a, b"\x70\x47")
        uc8.mem_write(0x0309E000, b"\x70\x47")
        pi = 0x0304B000
        c8_trace = []
        c8_next = {}
        def _c8_hk(u, addr, sz, _):
            nm = gp_stubs.get(addr)
            if not nm: return
            r0 = u.reg_read(UC_ARM_REG_R0)
            r1 = u.reg_read(UC_ARM_REG_R1)
            c8_trace.append((nm, r0))
            if nm == "memset_zero": u.mem_write(r0, b"\x00" * r1)
            elif nm == "CheckMsg": u.reg_write(UC_ARM_REG_R0, 0)
            elif nm == "FileNext":
                fi = 0x03022A8C
                u.mem_write(fi + 0x02, pack("<H", c8_next.get("cur_idx", 2)))
                u.mem_write(fi + 0x34, pack("<I", c8_next.get("dir", 0x100)))
                u.mem_write(fi + 0x38, pack("<I", c8_next.get("fnum", 1)))
                u.mem_write(fi + 0x44, pack("<I", c8_next.get("cue_mode", 1)))
                u.mem_write(fi + 0x48, pack("<I", c8_next.get("start", 120000)))
                u.mem_write(fi + 0x4C, pack("<I", c8_next.get("end", 240000)))
                u.mem_write(fi + 0x5C, bytes([c8_next.get("drv", 1)]))
        uc8.hook_add(UC_HOOK_CODE, _c8_hk)
        def run_c8(va, r0=0, r1=0):
            uc8.reg_write(UC_ARM_REG_R0, r0)
            uc8.reg_write(UC_ARM_REG_R1, r1)
            uc8.reg_write(UC_ARM_REG_SP, 0x0309D800)
            uc8.reg_write(UC_ARM_REG_LR, 0x0309E001)
            uc8.emu_start(va | 1, 0x0309E000)
            return uc8.reg_read(UC_ARM_REG_R0)
        def setup_c8(gapless_off=0, play_state=0, play_mode=0, shuffle=0, cur=1, total=10,
                     total_time=1800000, cue_mode=1, cue_start=0, cue_end=120000, stop_flag=0, mbox_eof=0):
            c8_trace.clear()
            uc8.mem_write(0x0302234C + 0x1A2, bytes([gapless_off]))
            uc8.mem_write(0x0304C2F8 + 0x0C, pack("<I", pi))
            uc8.mem_write(pi + 0x00, pack("<I", total_time))
            uc8.mem_write(pi + 0x1C, pack("<I", play_mode))
            uc8.mem_write(pi + 0x20, pack("<I", shuffle))
            uc8.mem_write(0x03022A18 + 0x0A, pack("<HH", stop_flag, play_state))
            uc8.mem_write(0x03022A18 + 0x10, pack("<III", 0x03038740, 1, 1))
            uc8.mem_write(0x03022A18 + 0x20, pack("<I", 64))
            uc8.mem_write(0x0304CA08 + 0x2C, pack("<I", mbox_eof))
            fi = 0x03022A8C
            uc8.mem_write(fi + 0x00, pack("<HH", total, cur))
            uc8.mem_write(fi + 0x34, pack("<II", 0x100, 1))
            uc8.mem_write(fi + 0x44, pack("<III", cue_mode, cue_start, cue_end))
            uc8.mem_write(fi + 0x5C, b"\x01")
            uc8.mem_write(fi + 0xF2, pack("<H", 3))
        # (a) cue_start_init clears CUE state, exits FREQ 12, enters FREQ 4, loads Mod 34
        uc8.mem_write(0x03092F00, pack("<II", 120000, 1))
        c8_trace.clear()
        run_c8(0x03092300)
        assert unpack_from("<II", uc8.mem_read(0x03092F00, 8)) == (0, 0)
        assert ("FREQ_Exit", 12) in c8_trace and ("FREQ_Enter", 4) in c8_trace and ("ModLoad", 0x22) in c8_trace
        # (b) Contiguous CUE Track 1 -> Track 2: boundary check keeps streaming (returns codec_ret=1),
        #     fires MSG 0xF6 ONCE, and cue_on_eof updates metadata & UI with ZERO AudioStop/AudioStart!
        setup_c8(cur=1, total=10, cue_start=0, cue_end=120000)
        assert run_c8(0x03092304, 1, 120000) == 1
        assert ("SendMsg", 0xF6) in c8_trace
        assert unpack_from("<I", uc8.mem_read(0x03092F00, 4))[0] == 120000
        # Second AudioDecode call at same CueEndTime before cue_on_eof runs -> NO duplicate 0xF6, keeps streaming!
        c8_trace.clear()
        assert run_c8(0x03092304, 2, 120000) == 2
        assert c8_trace == []
        # cue_on_eof swaps DB metadata to Track 2 with ZERO AudioStop/AudioStart!
        c8_next.update(cur_idx=2, dir=0x100, fnum=1, drv=1, cue_mode=1, start=120000, end=250000)
        run_c8(0x03092308)
        assert "FileNext" in [n for n, _ in c8_trace]
        assert "AudioStop" not in [n for n, _ in c8_trace] and "AudioStart" not in [n for n, _ in c8_trace]
        assert ("SendMsg", 0xFA) in c8_trace and ("SendMsg", 0x110) in c8_trace and ("SendMsg", 0x23) in c8_trace
        assert unpack_from("<H", uc8.mem_read(0x03022A18 + 0x5A, 2))[0] == 2
        assert unpack_from("<II", uc8.mem_read(0x03092F00, 8)) == (0, 0)
        # (c) Track 9 -> Track 10 (last track, CueEndTime == 0 -> auto-filled with TotalTime = 1800000)
        setup_c8(cur=9, total=10, total_time=1800000, cue_start=1500000, cue_end=1650000)
        assert run_c8(0x03092304, 1, 1650000) == 1
        c8_trace.clear()
        c8_next.update(cur_idx=10, dir=0x100, fnum=1, drv=1, cue_mode=1, start=1650000, end=0)
        run_c8(0x03092308)
        assert unpack_from("<I", uc8.mem_read(0x03022A8C + 0x4C, 4))[0] == 1800000
        assert "AudioStop" not in [n for n, _ in c8_trace]
        # (d) Mid-FN_FILE_NEXT IRQ race (cue_updating == 1) -> keeps streaming immediately!
        setup_c8(cur=1, total=10, cue_end=120000)
        uc8.mem_write(0x03092F04, pack("<I", 1))
        assert run_c8(0x03092304, 1, 120000) == 1 and c8_trace == []
        uc8.mem_write(0x03092F04, pack("<I", 0))
        # (e) Non-CUE track / Real EOF / Gapless OFF / Shuffle / Repeat-One / Last Track -> exact stock stop!
        for kw in (
            dict(gapless_off=1), dict(shuffle=1), dict(play_mode=1), dict(play_mode=5),
            dict(play_mode=8), dict(cur=10, total=10), dict(cue_end=1800000, total_time=1800000),
        ):
            setup_c8(**kw)
            uc8.mem_write(0x03092F00, pack("<II", 0, 0))
            assert run_c8(0x03092304, 1, kw.get("cue_end", 120000)) == 0, kw
            assert unpack_from("<H", uc8.mem_read(0x03022A18 + 0x0A, 2))[0] == 4
            assert ("memset_zero", 0x03038740) in c8_trace and ("SendMsg", 0xF6) in c8_trace
        # cue_on_eof on non-CUE or real EOF -> 100% stock AudioStop(0)
        for kw in (dict(cue_mode=0), dict(mbox_eof=1), dict(stop_flag=4)):
            setup_c8(**kw)
            uc8.mem_write(0x03092F00, pack("<II", 120000 if kw.get("cue_mode", 1) else 0, 0))
            run_c8(0x03092308)
            assert ("AudioStop", 0) in c8_trace and "FileNext" not in [n for n, _ in c8_trace], kw
        # (f) Next track crosses into a DIFFERENT file (e.g. All Songs) -> AudioStop(1) + AudioStart()
        setup_c8(cur=1, total=10, cue_start=0, cue_end=120000)
        uc8.mem_write(0x03092F00, pack("<II", 120000, 0))
        c8_next.update(cur_idx=2, dir=0x200, fnum=2, drv=1, cue_mode=0, start=0, end=0)
        run_c8(0x03092308)
        assert ("AudioStop", 1) in c8_trace and "AudioStart" in [n for n, _ in c8_trace]
        # Mod 18 cover art FREQ_Enter/Exit NOPed
        m18_cl, m18_ce, _ = unpack_from("<III", image, 0x208 + 18 * 32)
        m18_off = m18_cl - base + 0x200
        assert image[m18_off + (v3.mod18_freq_enter[0] - m18_ce) : m18_off + (v3.mod18_freq_enter[0] + 4 - m18_ce)] == b"\x00\xbf\x00\xbf"
        assert image[m18_off + (v3.mod18_freq_exit[0] - m18_ce) : m18_off + (v3.mod18_freq_exit[0] + 4 - m18_ce)] == b"\x00\xbf\x00\xbf"

    if gapless_v2 and not gapless_v8:
        # 3A. Emulate full 3-buffer PCM Ring FIFO lifecycle (Buf0/Buf1/Buf2 arbitration, staging copy, DMA ISR drain)
        uf = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uf.mem_map(0x03000000, 0x000A0000)
        uf.mem_write(m35_ce, m35_code)
        for a in gp_stubs:
            uf.mem_write(a, b"\x70\x47")
        uf.mem_write(0x0309E000, b"\x70\x47")
        dma_starts = []
        trig_cnt = [0]
        codec_bufs = []
        frame_seq = [0]
        def _fhk(u, addr, sz, _):
            nm = gp_stubs.get(addr)
            if not nm: return
            if nm == "DMA_Start":
                dma_starts.append((u.reg_read(UC_ARM_REG_R1), u.reg_read(UC_ARM_REG_R3)))
            elif nm == "TriggerDecode":
                trig_cnt[0] += 1
            elif nm == "CodecDecode":
                idx = u.mem_read(0x0304A740, 1)[0]
                buf = 0x03038740 + idx * 0x9000
                frame_seq[0] += 1
                # Fill 64 words (256 B) with unique frame tag so staging copy is verified byte-for-byte
                tag_data = b"".join(pack("<I", (frame_seq[0] << 16) | i) for i in range(64))
                u.mem_write(buf, tag_data)
                u.mem_write(0x0304A740, bytes([idx ^ 1]))
                u.mem_write(u.reg_read(UC_ARM_REG_R0), pack("<I", buf))
                u.mem_write(u.reg_read(UC_ARM_REG_R1), pack("<I", 64))
                codec_bufs.append(buf)
                u.reg_write(UC_ARM_REG_R0, 1)
        uf.hook_add(UC_HOOK_CODE, _fhk)
        def run_f(va, r0=0, r1=0):
            uf.reg_write(UC_ARM_REG_R0, r0)
            uf.reg_write(UC_ARM_REG_R1, r1)
            uf.reg_write(UC_ARM_REG_SP, 0x0309D800)
            uf.reg_write(UC_ARM_REG_LR, 0x0309E001)
            uf.emu_start(va | 1, 0x0309E000)
            return uf.reg_read(UC_ARM_REG_R0)

        # Init FIFO
        run_f(0x03092300)
        assert unpack_from("<III", uf.mem_read(0x03092F00, 12)) == (0x47415032, 0, 0)
        # Frame 1 -> decoded to Buf0, starts DMA ch 5 directly on Buf0, triggers decode
        assert run_f(0x03092310, 0x03022A28, 0x03022A38) == 1
        run_f(0x03092314)
        assert dma_starts == [(0x03038740, 64)] and trig_cnt[0] == 1
        assert unpack_from("<II", uf.mem_read(0x03092F04, 8)) == (0, 0x03038740)
        # Frame 2 -> decoded to Buf1 (never touches live Buf0!), queued in q[0], triggers decode for Frame 3!
        assert run_f(0x03092310, 0x03022A28, 0x03022A38) == 1
        assert codec_bufs[-1] == 0x03041740
        run_f(0x03092314)
        assert trig_cnt[0] == 2
        assert unpack_from("<IIII", uf.mem_read(0x03092F04, 16)) == (1, 0x03038740, 0x03041740, 64)
        # Frame 3 -> {Buf0, Buf1} both busy -> stages Frame 2 (Buf1) into Buf2 (0x03093000) byte-for-byte, decodes Frame 3 into Buf1!
        assert run_f(0x03092310, 0x03022A28, 0x03022A38) == 1
        assert codec_bufs[-1] == 0x03041740
        gold_f2 = b"".join(pack("<I", (2 << 16) | i) for i in range(64))
        assert bytes(uf.mem_read(0x03093000, 256)) == gold_f2
        run_f(0x03092314)
        # FIFO now FULL: DMA=Buf0 (Frame 1), q[0]=Buf2 (Frame 2), q[1]=Buf1 (Frame 3)!
        assert unpack_from("<IIIIII", uf.mem_read(0x03092F04, 24)) == (2, 0x03038740, 0x03093000, 64, 0x03041740, 64)
        # Extra decode call while FULL returns 2 (skip) without overwriting any buffer!
        assert run_f(0x03092310, 0x03022A28, 0x03022A38) == 2
        # DMA ISR finishes Frame 1 (Buf0) -> pops Frame 2 (Buf2) to DMA ch 5, shifts Frame 3 (Buf1) to q[0]!
        run_f(0x0309230C)
        assert dma_starts[-1] == (0x03093000, 64)
        assert unpack_from("<IIII", uf.mem_read(0x03092F04, 16)) == (1, 0x03093000, 0x03041740, 64)
        # Next decode picks Buf0 (zero copy!)
        assert run_f(0x03092310, 0x03022A28, 0x03022A38) == 1
        assert codec_bufs[-1] == 0x03038740
        # Pause (AudioStopFlag = 4) -> DMA ISR stops DMA & clears FIFO
        uf.mem_write(0x03022A22, pack("<H", 4))
        run_f(0x0309230C)
        assert unpack_from("<II", uf.mem_read(0x03092F04, 8)) == (0, 0) and unpack_from("<I", uf.mem_read(0x03022A30, 4))[0] == 0

        if gapless_v7:
            # 3A-v7: Verify lock-free Buf0/Buf1 -> Buf2 copy unlocks IRQ 0x16 BEFORE copy
            # AND cleanly handles mid-copy DMA ISR pop race without overwriting active DMA!
            uf.mem_write(0x03022A22, pack("<H", 0))
            uf.mem_write(0x03022A30, pack("<I", 1))
            uf.mem_write(0x03092F00, pack("<IIIIII", 0x47415032, 1, 0x03038740, 0x03041740, 64, 0))
            race_fired = [False]
            irq_trace = []
            def _race_hk(u, addr, sz, _):
                nm = gp_stubs.get(addr)
                if nm in ("IntEnable", "IntDisable"):
                    irq_trace.append((nm, u.reg_read(UC_ARM_REG_R0)))
                    if nm == "IntEnable" and u.reg_read(UC_ARM_REG_R0) == 0x16 and not race_fired[0]:
                        # Simulate DMA ISR popping q[0] (Buf1) -> dma_ptr right during the lock-free copy!
                        race_fired[0] = True
                        u.mem_write(0x03092F04, pack("<III", 0, 0x03041740, 0))
            h_race = uf.hook_add(UC_HOOK_CODE, _race_hk)
            uf.ctl_flush_tb()
            assert run_f(0x03092310, 0x03022A28, 0x03022A38) == 1
            uf.hook_del(h_race)
            uf.ctl_flush_tb()
            assert race_fired[0] and ("IntEnable", 0x16) in irq_trace
            # Race detected: did NOT corrupt q0_ptr=Buf2, and cleanly picked newly-freed Buf0!
            assert codec_bufs[-1] == 0x03038740, hex(codec_bufs[-1])
            assert unpack_from("<II", uf.mem_read(0x03092F04, 8)) == (0, 0x03041740)

        if gapless_v4:
            # 3A-v4: Zero-length PCM guard in gapless_post_decode + 24-bit odd-sample word round-up in gapless_mod54_dma_start
            uf.mem_write(0x03022A22, pack("<H", 0))
            uf.mem_write(0x03022A28, pack("<I", 0x03038740))
            uf.mem_write(0x03022A38, pack("<I", 0))  # AudioOutLen == 0
            dma_before = len(dma_starts)
            trig_before = trig_cnt[0]
            run_f(0x03092314)
            assert len(dma_starts) == dma_before and trig_cnt[0] == trig_before + 1

            # gapless_mod54_dma_start (0x03092318): 24-bit odd 1359 samples (8154 B -> 2038+1=2039 words)
            uf.reg_write(UC_ARM_REG_R0, 0)
            uf.reg_write(UC_ARM_REG_R1, 0x03030000)
            uf.reg_write(UC_ARM_REG_R2, 0x03038740)
            uf.reg_write(UC_ARM_REG_R3, 8154 >> 2)
            uf.reg_write(UC_ARM_REG_R5, 8154)
            uf.reg_write(UC_ARM_REG_R7, 0x0304F6E4)
            uf.reg_write(UC_ARM_REG_SP, 0x0309D800)
            uf.reg_write(UC_ARM_REG_LR, 0x0309E001)
            uf.emu_start(0x03092319, 0x0309E000)
            assert dma_starts[-1] == (0x03030000, 2039), dma_starts[-1]

            # gapless_mod54_dma_start: even 16-bit 4096 samples (16384 B -> 4096 words exact)
            uf.reg_write(UC_ARM_REG_R1, 0x03030000)
            uf.reg_write(UC_ARM_REG_R3, 16384 >> 2)
            uf.reg_write(UC_ARM_REG_R5, 16384)
            uf.reg_write(UC_ARM_REG_SP, 0x0309D800)
            uf.reg_write(UC_ARM_REG_LR, 0x0309E001)
            uf.emu_start(0x03092319, 0x0309E000)
            assert dma_starts[-1] == (0x03030000, 4096), dma_starts[-1]

            # gapless_mod54_dma_start: 0-byte frame -> skips DMA_Start, sets [r7] = 1
            uf.mem_write(0x0304F6E4, pack("<H", 0))
            dma_before = len(dma_starts)
            uf.reg_write(UC_ARM_REG_R3, 0)
            uf.reg_write(UC_ARM_REG_R5, 0)
            uf.reg_write(UC_ARM_REG_R7, 0x0304F6E4)
            uf.reg_write(UC_ARM_REG_SP, 0x0309D800)
            uf.reg_write(UC_ARM_REG_LR, 0x0309E001)
            uf.emu_start(0x03092319, 0x0309E000)
            assert len(dma_starts) == dma_before and unpack_from("<H", uf.mem_read(0x0304F6E4, 2))[0] == 1

    def sim_gp(old_codec=6, new_codec=6, old_sr=44100, new_sr=44100, play_mode=0, cur_file=1, total_files=10,
               media_type=0x0E, next_ext=b"FLA", gapless_disabled=0, shuffle=0,
               old_dir=0x100, new_dir=0x100, old_drv=1, new_drv=1,
               old_album="丑奴儿", new_album="丑奴儿"):
        ug = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        ug.mem_map(0x03000000, 0x000A0000)
        ug.mem_write(m35_ce, m35_code)
        for a in gp_stubs:
            ug.mem_write(a, b"\x70\x47")
        ug.mem_write(0x0309E000, b"\x70\x47")
        pi = 0x0304B000
        ug.mem_write(0x0302234C + 0x1A2, bytes([gapless_disabled]))
        ug.mem_write(0x0304C2F8 + 0x0C, pack("<I", pi))
        ug.mem_write(0x030045CC, pack("<I", 0x0305AAAB))
        ug.mem_write(0x030045D0, pack("<I", 0x0305AAAF))
        ug.mem_write(0x030045D8, pack("<I", 2))
        ug.mem_write(0x03022A2C, pack("<I", 1))
        ug.mem_write(0x03022A30, pack("<I", 1))
        ug.mem_write(0x0304CA84, pack("<I", old_codec))
        ug.mem_write(0x0304F718, pack("<I", 0x12345))
        ug.mem_write(pi + 0x08, pack("<I", old_sr))
        ug.mem_write(pi + 0x10, pack("<I", 2))
        ug.mem_write(pi + 0x1C, pack("<I", play_mode))
        ug.mem_write(pi + 0x20, pack("<I", shuffle))
        ug.mem_write(pi + 0x9C, pack("<I", 16))
        ug.mem_write(0x03022A8C, pack("<HH", total_files, cur_file))
        ug.mem_write(0x03022A8C + 0x34, pack("<I", old_dir))
        ug.mem_write(0x03022A8C + 0x5C, bytes([old_drv]))
        ug.mem_write(0x03022A8C + 0xF2, pack("<H", media_type))
        ug.mem_write(0x0304C70C, (old_album + "\x00").encode("utf-16le").ljust(254, b"\x00"))
        ug.mem_write(0x03092F00, pack("<III", 0x47415032, 1, 0x03038740))
        trace = []
        drain_ticks = [2]
        def _hk(u, addr, sz, _):
            nm = gp_stubs.get(addr)
            if not nm: return
            r0 = u.reg_read(UC_ARM_REG_R0)
            r1 = u.reg_read(UC_ARM_REG_R1)
            trace.append((nm, r0))
            if nm == "memset_zero": u.mem_write(r0, b"\x00" * r1)
            elif nm == "CheckMsg": u.reg_write(UC_ARM_REG_R0, 0)
            elif nm == "FileNext":
                u.mem_write(0x03022A8C + 0x02, pack("<H", (cur_file % total_files) + 1))
                u.mem_write(0x03022A8C + 0x34, pack("<I", new_dir))
                u.mem_write(0x03022A8C + 0x5C, bytes([new_drv]))
                if media_type in (0, 1, 3, 4, 5):
                    u.mem_write(0x0304C70C, (new_album + "\x00").encode("utf-16le").ljust(254, b"\x00"))
            elif nm == "FileOpenDirect":
                u.mem_write(r0, b"TRACK02 " + next_ext)
                u.reg_write(UC_ARM_REG_R0, 3)
            elif nm == "Mod34_FileOpen":
                u.mem_write(0x0304CA84, pack("<I", new_codec))
                u.reg_write(UC_ARM_REG_R0, 0)
            elif nm == "FileLen_Stub": u.reg_write(UC_ARM_REG_R0, 0x100000)
            elif nm == "AudioCodecOpen":
                u.mem_write(0x0304CA08 + 0x24, pack("<I", 1))
                u.mem_write(pi + 0x08, pack("<I", new_sr))
                u.mem_write(pi + 0x10, pack("<I", 2))
                u.mem_write(pi + 0x9C, pack("<I", 16))
                u.reg_write(UC_ARM_REG_R0, 0)
            elif nm == "TriggerDecode":
                u.mem_write(0x03022A2C, pack("<I", 0))
                u.mem_write(0x03092F04, pack("<I", 2))  # q_cnt = 2 (FIFO full)
                u.mem_write(0x03092F1C, pack("<I", 1))  # t2_queued_cnt = 1
            elif nm == "DelayMs":
                if drain_ticks[0] > 0:
                    drain_ticks[0] -= 1
                    if drain_ticks[0] == 0:
                        u.mem_write(0x03092F04, pack("<I", 0))  # FIFO drained!
            elif nm == "DMA_IsBusy":
                u.reg_write(UC_ARM_REG_R0, 1 if drain_ticks[0] > 0 else 0)
        ug.hook_add(UC_HOOK_CODE, _hk)
        ug.reg_write(UC_ARM_REG_SP, 0x0309D800)
        ug.reg_write(UC_ARM_REG_LR, 0x0309E001)
        ug.emu_start(0x03092309, 0x0309E000)
        return trace, unpack_from("<I", ug.mem_read(0x0304F718, 4))[0]

    if not gapless_v8:
        tr_flac_m3u, dma_cnt_after = sim_gp(6, 6, 44100, 44100, media_type=0x0E, next_ext=b"FLA")
        names_flac = [n for n, _ in tr_flac_m3u]
        assert "BcoreFileSync" in names_flac and "BcoreStop" not in names_flac and "DAC_SetVol" not in names_flac and "I2S_Stop" not in names_flac
        assert names_flac.index("TriggerDecode") < names_flac.index("ParseID3")
        if gapless_v2:
            # Zero SPI NOR loads on same-codec FLAC->FLAC & DMA counter preserved!
            assert "ModLoad" not in names_flac and "Mod34_FileOpen" not in names_flac and "EQ_LoadMod37" not in names_flac
            assert "FileGetName" not in names_flac  # M3U FileNext already populated LFN
            assert dma_cnt_after == 0x12345
            # Album playback (media_type=3) calls deferred FileGetName AFTER TriggerDecode
            tr_flac_alb, _ = sim_gp(6, 6, 44100, 44100, media_type=3, next_ext=b"FLA")
            names_alb = [n for n, _ in tr_flac_alb]
            assert "FileGetName" in names_alb and names_alb.index("TriggerDecode") < names_alb.index("FileGetName")
            # Mixed-codec playlist (FLAC -> MP3) falls back cleanly to Mod 34 + BcoreStop + CodecLoader
            tr_mix, _ = sim_gp(6, 0, 44100, 44100, media_type=0x0E, next_ext=b"MP3")
            names_mix = [n for n, _ in tr_mix]
            assert "Mod34_FileOpen" in names_mix and "BcoreStop" in names_mix and "CodecLoader" in names_mix
            if gapless_v4:
                # 0324 zero-PLL-switch guarantees: ZERO FREQ_Enter / FREQ_Exit during live-DMA handoff!
                assert "FREQ_Enter" not in names_flac and "FREQ_Exit" not in names_flac, names_flac
                assert "FREQ_Enter" not in names_alb and "FREQ_Exit" not in names_alb, names_alb
                # Same-format MP3->MP3 also avoids Mod34_ExitFreq & AudioSetFreq completely!
                tr_mp3, _ = sim_gp(0, 0, 44100, 44100, media_type=3, next_ext=b"MP3")
                names_mp3 = [n for n, _ in tr_mp3]
                assert "Mod34_ExitFreq" not in names_mp3 and "AudioSetFreq" not in names_mp3
                assert "FREQ_Enter" not in names_mp3 and "FREQ_Exit" not in names_mp3
                # Mod 18 cover art FREQ_Enter(0x1A) / FREQ_Exit(0x1A) NOPed
                m18_cl, m18_ce, _ = unpack_from("<III", image, 0x208 + 18 * 32)
                m18_off = m18_cl - base + 0x200
                assert image[m18_off + (0x030848E6 - m18_ce) : m18_off + (0x030848EA - m18_ce)] == b"\x00\xbf\x00\xbf"
                assert image[m18_off + (0x03084976 - m18_ce) : m18_off + (0x0308497A - m18_ce)] == b"\x00\xbf\x00\xbf"
        tr_reclk, _ = sim_gp(6, 6, 44100, 96000)
        names_reclk = [n for n, _ in tr_reclk]
        if gapless_v7:
            # 0327: SR change drains Track N cleanly, tears down, and invokes 100% stock AudioStart
            # (full hardware crystal GPIO2_1/GPIO2_14 switch -> eliminates pitch-down forever!).
            assert "I2S_Stop" in names_reclk and "AudioStart" in names_reclk and "DAC_SetRate1" not in names_reclk
            assert names_reclk.index("DMA_IsBusy") < names_reclk.index("Mod34_ExitFreq") < names_reclk.index("AudioStart")
            # 0327 Smart Same-Album Consecutive-Track Gating tests:
            # (a) Different folder (DirClus mismatch) -> drain + AudioStop(1) + stock AudioStart (no double FileNext!)
            tr_diff_dir, _ = sim_gp(6, 6, 44100, 44100, media_type=0x0E, old_dir=0x100, new_dir=0x200)
            assert ("AudioStop", 1) in tr_diff_dir and "AudioStart" in [n for n, _ in tr_diff_dir]
            assert "BcoreFileSync" not in [n for n, _ in tr_diff_dir]
            # (b) Same flat folder, different DB Album tag (MediaType=0 All Songs: 无常 -> 雾中沉溺的蓝) -> stock fallback!
            tr_diff_alb, _ = sim_gp(6, 6, 44100, 48000, media_type=0, old_dir=0x100, new_dir=0x100, old_album="专辑A", new_album="专辑B")
            assert ("AudioStop", 1) in tr_diff_alb and "AudioStart" in [n for n, _ in tr_diff_alb]
            assert "BcoreFileSync" not in [n for n, _ in tr_diff_alb]
            # (c) Shuffle ON -> stock AudioStop(0) BEFORE FileNext!
            tr_shuf, _ = sim_gp(6, 6, 44100, 44100, media_type=3, shuffle=1)
            assert ("AudioStop", 0) in tr_shuf and "FileNext" not in [n for n, _ in tr_shuf]
            # (d) Repeat-One (PlayMode 1 & 5) -> stock AudioStop(0)!
            for rm in (1, 5):
                tr_r1, _ = sim_gp(6, 6, 44100, 44100, play_mode=rm)
                assert ("AudioStop", 0) in tr_r1 and "FileNext" not in [n for n, _ in tr_r1]
            # (e) Last track wrapping in Album Repeat (PlayMode 0, cur=10, total=10) -> stock AudioStop(0)!
            tr_wrap, _ = sim_gp(6, 6, 44100, 44100, play_mode=0, cur_file=10, total_files=10)
            assert ("AudioStop", 0) in tr_wrap and "FileNext" not in [n for n, _ in tr_wrap]
        else:
            assert "I2S_Stop" in names_reclk and "DAC_SetRate1" in names_reclk and "I2S_SetRate" in names_reclk
            if gapless_v4:
                # On SR change, Track N FIFO drains BEFORE Mod34_ExitFreq / AudioSetFreq touch SysPLL!
                assert names_reclk.index("DMA_IsBusy") < names_reclk.index("Mod34_ExitFreq") < names_reclk.index("AudioSetFreq")
        tr_end, _ = sim_gp(6, 6, 44100, 44100, play_mode=2, cur_file=10, total_files=10)
        assert ("AudioStop", 0) in tr_end

    if gapless_v2:
        # 4. Unicorn verify Mod 40 Album TrackNumber/DiscNumber sort fix + full Mod 40 pipeline safety!
        m40_cl, m40_ce, m40_len = unpack_from("<III", image, 0x208 + 40 * 32)
        m40_helper_va = v3.mod40_helper_va if gapless_v3 else 0x0307FC4C
        m40_code = image[m40_cl - base + 0x200 : m40_cl - base + 0x200 + m40_len]
        m40_ws_va = 0x0307FDCC if is_v310 else 0x0307FC4C
        if gapless_v3:
            # Verify Mod 40 live workspace is 100% untouched stock zeros!
            ws_off = m40_ws_va - m40_ce
            assert not any(m40_code[ws_off : ws_off + 0x2A0]), "Mod 40 live workspace must stay zeroed!"

        u40 = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u40.mem_map(0x03000000, 0x000A0000)
        u40.mem_write(m40_ce, m40_code)
        u40.mem_write(v3.fn_mod40_read, b"\x70\x47")  # FlashRead stub
        u40.mem_write(0x03054EE0, b"\x70\x47")  # Pinyin lookup stub (identity)
        u40.mem_write(0x03061880, b"\x70\x47")  # WdtFeed stub
        u40.mem_write(v3.fn_mod_load, b"\x70\x47")  # ModLoad stub
        u40.mem_write(0x0305529E, b"\x70\x47")  # memcpy stub (handled in hook)
        u40.mem_write(0x0309FF80, b"\x70\x47")
        # Build synthetic 24-byte [disc(4) + track(4) + fn(4)] DB slices at fake flash addresses
        tracks = [
            ("D1T01_intro",   "0001", "0001", "Intr"),
            ("D1T02_chounuer","0001", "0002", "丑奴儿 "),
            ("D1T09_lanni",   "0001", "0009", "烂泥  "),
            ("D1T10_shanhai", "0001", "0010", "山海  "),
            ("D1T11_dafeng",  "0001", "0011", "大风吹 "),
            ("D2T01_bonus",   "0002", "0001", "A_Bn"),
            ("NoTag_01",      "0000", "0000", "01_A"),
            ("NoTag_02",      "0000", "0000", "02_B"),
            ("NoTag_Eng",     "0000", "0000", "Echo"),
            ("NoTag_CN",      "0000", "0000", "大风吹 "),
        ]
        flash_mem = {}
        for idx, (_, d, t, fn) in enumerate(tracks):
            rec = (d + t + fn[:4].ljust(4, "\x00")).encode("utf-16le")
            assert len(rec) == 24
            flash_mem[0x10000 + idx * 0x800 + 0x14] = rec
        flash_mem[0x20000 + 0x600] = "丑奴儿\x00".encode("utf-16le")
        flash_calls = []
        code_writes = []
        def _m40_hk(u, addr, sz, _):
            if addr == v3.fn_mod40_read:
                faddr = u.reg_read(UC_ARM_REG_R1)
                flen = u.reg_read(UC_ARM_REG_R2)
                fdst = u.reg_read(UC_ARM_REG_R3)
                flash_calls.append((faddr, flen))
                u.mem_write(fdst, flash_mem[faddr][:flen])
            elif addr == 0x0305529E:
                dst = u.reg_read(UC_ARM_REG_R0)
                src = u.reg_read(UC_ARM_REG_R1)
                cnt = u.reg_read(UC_ARM_REG_R2)
                u.mem_write(dst, bytes(u.mem_read(src, cnt)))
        u40.hook_add(UC_HOOK_CODE, _m40_hk)
        u40.hook_add(UC_HOOK_MEM_WRITE, lambda u, k, a, s, v, d: code_writes.append(hex(a)),
                     begin=m40_ce, end=m40_ws_va - 1)

        # Verify non-0x14 key (Album name 0x600) tail-calls FlashRead(len=8) untouched
        u40.reg_write(UC_ARM_REG_R0, 0)
        u40.reg_write(UC_ARM_REG_R1, 0x20000 + 0x600)
        u40.reg_write(UC_ARM_REG_R2, 8)
        u40.reg_write(UC_ARM_REG_R3, 0x03020000)
        u40.reg_write(UC_ARM_REG_R6, 0x600)
        u40.reg_write(UC_ARM_REG_SP, 0x03024000)
        u40.reg_write(UC_ARM_REG_LR, 0x0309FF81)
        u40.emu_start(m40_helper_va | 1, 0x0309FF80)
        assert flash_calls[-1] == (0x20000 + 0x600, 8)
        assert bytes(u40.mem_read(0x03020000, 8)) == "丑奴儿\x00".encode("utf-16le")

        # Run REAL Mod 40 pipeline: InitBuckets(1) -> LoadSortKeys(0x14, 10, 0) -> SortRun(0, 10, out, 1, 0)!
        m40_init_va = 0x0307F380 if is_v310 else 0x0307F1E6
        m40_load_va = 0x0307F404 if is_v310 else 0x0307F26A
        m40_sort_va = 0x0307F7E0 if is_v310 else 0x0307F656
        if gapless_v3:
            # Set DB sector base so (db_sector << 9) == 0x10000 (sector = 0x80)
            u40.mem_write(0x030248C4, pack("<I", 0x80))
            db_base_ptr = unpack_from("<I", m40_code, (0x0307F560 if is_v310 else 0x0307F568) - m40_ce)[0]
            u40.mem_write(db_base_ptr, pack("<I", 0x80))
            node_base = unpack_from("<I", m40_code, (0x0307F584 if is_v310 else 0x0307F560) - m40_ce)[0]
            shuffled_ids = [4, 9, 2, 7, 0, 5, 8, 3, 6, 1]
            u40.mem_write(node_base + 0x1D000, pack("<" + "H" * len(shuffled_ids), *shuffled_ids))
            # 1) Init bucket thresholds & heads
            u40.reg_write(UC_ARM_REG_R0, 1)
            u40.reg_write(UC_ARM_REG_SP, 0x03024000)
            u40.reg_write(UC_ARM_REG_LR, 0x0309FF81)
            u40.emu_start(m40_init_va | 1, 0x0309FF80)
            # 2) Load keys for all 10 tracks
            u40.reg_write(UC_ARM_REG_R0, 0x14)
            u40.reg_write(UC_ARM_REG_R1, len(tracks))
            u40.reg_write(UC_ARM_REG_R2, 0)
            u40.reg_write(UC_ARM_REG_SP, 0x03024000)
            u40.reg_write(UC_ARM_REG_LR, 0x0309FF81)
            u40.emu_start(m40_load_va | 1, 0x0309FF80)
            # 3) Sort all 10 tracks
            u40.mem_write(0x03024000, pack("<I", 0))
            u40.reg_write(UC_ARM_REG_R0, 0)
            u40.reg_write(UC_ARM_REG_R1, len(tracks))
            u40.reg_write(UC_ARM_REG_R2, 0x03020800)
            u40.reg_write(UC_ARM_REG_R3, 1)
            u40.reg_write(UC_ARM_REG_SP, 0x03024000)
            u40.reg_write(UC_ARM_REG_LR, 0x0309FF81)
            u40.emu_start(m40_sort_va | 1, 0x0309FF80)
            # Zero writes into Mod 40 code region during full sort!
            assert code_writes == [], f"Mod 40 overwrote its own code: {code_writes[:8]}"
            out_ids = list(unpack_from("<" + "H" * len(tracks), u40.mem_read(node_base + 0x1D000, len(tracks) * 2)))
            assert out_ids == list(range(len(tracks))), ([tracks[i][0] for i in out_ids], [t[0] for t in tracks])

            if gapless_v8:
                # 4B. Verify 0328+ Mod 40 CUE compilation album sorting:
                cue_tracks = [
                    ("CUE_01", "ZZ", "01"),
                    ("CUE_02", "AA", "02"),
                    ("CUE_09", "草东", "09"),
                    ("CUE_10", "BB", "10"),
                    ("CUE_11", "CC", "11"),
                ]
                for idx, (_, art2, t2) in enumerate(cue_tracks):
                    rec = (art2 + t2 + "\x00" * 8).encode("utf-16le")
                    assert len(rec) == 24
                    flash_mem[0x10000 + idx * 0x800 + 0x14] = rec
                shuf_cue = [3, 0, 4, 1, 2]
                u40.mem_write(node_base + 0x1D000, pack("<" + "H" * len(shuf_cue), *shuf_cue))
                u40.reg_write(UC_ARM_REG_R0, 1); u40.reg_write(UC_ARM_REG_SP, 0x03024000); u40.reg_write(UC_ARM_REG_LR, 0x0309FF81)
                u40.emu_start(m40_init_va | 1, 0x0309FF80)
                u40.reg_write(UC_ARM_REG_R0, 0x14); u40.reg_write(UC_ARM_REG_R1, len(cue_tracks)); u40.reg_write(UC_ARM_REG_R2, 0)
                u40.reg_write(UC_ARM_REG_SP, 0x03024000); u40.reg_write(UC_ARM_REG_LR, 0x0309FF81)
                u40.emu_start(m40_load_va | 1, 0x0309FF80)
                u40.mem_write(0x03024000, pack("<I", 0))
                u40.reg_write(UC_ARM_REG_R0, 0); u40.reg_write(UC_ARM_REG_R1, len(cue_tracks)); u40.reg_write(UC_ARM_REG_R2, 0x03020800); u40.reg_write(UC_ARM_REG_R3, 1)
                u40.reg_write(UC_ARM_REG_SP, 0x03024000); u40.reg_write(UC_ARM_REG_LR, 0x0309FF81)
                u40.emu_start(m40_sort_va | 1, 0x0309FF80)
                out_cue = list(unpack_from("<" + "H" * len(cue_tracks), u40.mem_read(node_base + 0x1D000, len(cue_tracks) * 2)))
                assert out_cue == list(range(len(cue_tracks))), ([cue_tracks[i][0] for i in out_cue], [t[0] for t in cue_tracks])

            # 5. Unicorn verify Mod 32 Loop Setting -> Gapless toggle + Mod 35 runtime ON/OFF switch
            m32_cl, m32_ce, m32_len = unpack_from("<III", image, 0x208 + 32 * 32)
            m32_code = image[m32_cl - base + 0x200 : m32_cl - base + 0x200 + m32_len]
            u32 = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
            u32.mem_map(0x03000000, 0x000A0000)
            u32.mem_write(m32_ce, m32_code)
            saved_flash = [0]
            save_sys_va = 0x0306E514 if is_v310 else 0x0306E4E8
            m32_disp_va = 0x03082CE8 if is_v310 else 0x03082CBC
            u32.mem_write(save_sys_va, b"\x70\x47")
            u32.mem_write(0x0309FF80, b"\x70\x47")
            u32.hook_add(UC_HOOK_CODE, lambda u, a, s, d: saved_flash.__setitem__(0, saved_flash[0] + 1),
                         begin=save_sys_va, end=save_sys_va)
            # 5A. Default (SYS_CFG[0x1A2]==0 -> ON): entering 0x012D highlights index 1 (开启)
            u32.mem_write(0x0302234C + 0x1A2, b"\x00")
            u32.reg_write(UC_ARM_REG_R0, 1)
            u32.reg_write(UC_ARM_REG_R4, 0x03020000)
            u32.reg_write(UC_ARM_REG_R5, 0x012D)
            u32.reg_write(UC_ARM_REG_R6, 0x03020100)
            u32.reg_write(UC_ARM_REG_R7, 0x0302234C)
            u32.reg_write(UC_ARM_REG_SP, 0x03024000)
            u32.emu_start(v3.mod32_init_hook | 1, v3.mod32_init_done)
            assert unpack_from("<H", u32.mem_read(0x0302000C, 2))[0] == 1
            # 5B. Clicking 0x012E (关闭, r4=0) via action dispatcher sets SYS_CFG[0x1A2]=1 & saves Flash!
            u32.reg_write(UC_ARM_REG_R0, 0x012E)
            u32.reg_write(UC_ARM_REG_R1, 0)
            u32.reg_write(UC_ARM_REG_SP, 0x03024000)
            u32.reg_write(UC_ARM_REG_LR, 0x0309FF81)
            u32.emu_start(m32_disp_va | 1, 0x0309FF80)
            assert u32.mem_read(0x0302234C + 0x1A2, 1) == b"\x01" and saved_flash[0] == 1
            # 5C. Re-entering 0x012D now highlights index 0 (关闭)
            u32.reg_write(UC_ARM_REG_R0, 1)
            u32.reg_write(UC_ARM_REG_R4, 0x03020000)
            u32.reg_write(UC_ARM_REG_R5, 0x012D)
            u32.reg_write(UC_ARM_REG_R6, 0x03020100)
            u32.reg_write(UC_ARM_REG_R7, 0x0302234C)
            u32.reg_write(UC_ARM_REG_SP, 0x03024000)
            u32.emu_start(v3.mod32_init_hook | 1, v3.mod32_init_done)
            assert unpack_from("<H", u32.mem_read(0x0302000C, 2))[0] == 0
            # 5D. Clicking 0x012F (开启, r4=1) sets SYS_CFG[0x1A2]=0 & saves Flash!
            u32.reg_write(UC_ARM_REG_R0, 0x012F)
            u32.reg_write(UC_ARM_REG_R1, 1)
            u32.reg_write(UC_ARM_REG_SP, 0x03024000)
            u32.reg_write(UC_ARM_REG_LR, 0x0309FF81)
            u32.emu_start(m32_disp_va | 1, 0x0309FF80)
            assert u32.mem_read(0x0302234C + 0x1A2, 1) == b"\x00" and saved_flash[0] == 2
            # 5E. Mod 35 runtime toggle: when SYS_CFG[0x1A2]==1 (OFF), falls back to stock AudioStop(0)!
            if not gapless_v8:
                tr_off, _ = sim_gp(6, 6, 44100, 44100, gapless_disabled=1)
                assert ("AudioStop", 0) in tr_off and "BcoreFileSync" not in [n for n, _ in tr_off]
            # 5F. Verify menu tree nodes in CN/EN + Mod 32 About version strings
            en_menu_base = v3.menu_base + 2 * 454 * 0x102
            assert unpack_from("<H", image, v3.menu_base + 0xF5 * 0x102 + 0x0E)[0] == 3
            assert unpack_from("<H", image, v3.menu_base + 0xF5 * 0x102 + 0x14)[0] == 0x012D
            assert image[v3.menu_base + 0x12D * 0x102 + 0x3A : v3.menu_base + 0x12D * 0x102 + 0x44] == "无缝播放\x00".encode("utf-16le")
            assert image[en_menu_base + 0x12D * 0x102 + 0x3A : en_menu_base + 0x12D * 0x102 + 0x4A] == "Gapless\x00".encode("utf-16le")
            if gapless_v9:
                # Verify Mod 27 CUE cover art & 3-theme CUE lyrics unlocks
                m27_cl, m27_ce, _ = unpack_from("<III", image, 0x208 + 27 * 32)
                m27_off = m27_cl - base + 0x200
                m27_cov_va = v3.mod27_cover_hook[0]
                assert image[m27_off + (m27_cov_va - m27_ce) : m27_off + (m27_cov_va + 8 - m27_ce)] == b"\x00\xbf" * 4
                for lrc_va, _ in v3.mod27_lrc_hooks:
                    assert image[m27_off + (lrc_va - m27_ce) : m27_off + (lrc_va + 2 - m27_ce)] == b"\x00\xbf"
                ver_en_off, ver_cn_off = v3.about_ver_offsets
                ver_txt = v3.about_new_ver
                assert image[ver_en_off - 18 : ver_en_off + 14] == ("Software:" + ver_txt).encode("utf-16le")
                assert image[ver_cn_off - 10 : ver_cn_off + 14] == ("软件版本:" + ver_txt).encode("utf-16le")
                tag = "0330" if rev_minor >= 0x30 else "0329"
                print(f"{tag} {profile.name} zero-interrupt FLAC+CUE seamless + CUE cover art & 3-theme synced lyrics unlock (100% stock single-track/cross-SR audio, AudioCueSeek 0ms fix, SetSysFreq live-DMA guard, Mod 40 CUE+Album sort, Loop Setting toggle, About {ver_txt[:-1]}) passed.", flush=True)
            elif gapless_v8:
                assert image[0x9D09C:0x9D0BC] == "Software:3.0.28\x00".encode("utf-16le")
                assert image[0x9D0BC:0x9D0D4] == "软件版本:3.0.28\x00".encode("utf-16le")
                print("0328 V3.0.0 zero-interrupt single-file FLAC+CUE seamless playback (100% stock single-track/cross-SR audio, Mod 33 AudioCueSeek +1500ms fix, SetSysFreq live-DMA guard, Mod 40 CUE+Album sort, Loop Setting toggle, About 3.0.28) passed.", flush=True)
            elif gapless_v7:
                assert image[0x9D09C:0x9D0BC] == "Software:3.0.27\x00".encode("utf-16le")
                assert image[0x9D0BC:0x9D0D4] == "软件版本:3.0.27\x00".encode("utf-16le")
                print("0327 V3.0.0 smart same-album zero-click gapless (Mod 78 8 KB open-cache + 36-bit ParseSTREAMINFO + lock-free Buf2 + same-album gating + stock crystal fallback + About 3.0.27) passed.", flush=True)
            elif gapless_v6:
                assert image[0x9D09C:0x9D0BC] == "Software:3.0.26\x00".encode("utf-16le")
                assert image[0x9D0BC:0x9D0D4] == "软件版本:3.0.26\x00".encode("utf-16le")
                print("0326 V3.0.0 sample-exact zero-PLL-glitch gapless (global SetSysFreq live-DMA guard + Mod 78 36-bit ParseSTREAMINFO fix + full-FIFO prefill + Mod 40 sort + Loop Setting toggle + About 3.0.26) passed.", flush=True)
            elif gapless_v5:
                assert image[0x9D09C:0x9D0BC] == "Software:3.0.25\x00".encode("utf-16le")
                assert image[0x9D0BC:0x9D0D4] == "软件版本:3.0.25\x00".encode("utf-16le")
                print("0325 V3.0.0 sample-exact 3-buf PCM FIFO gapless (Mod 78 36-bit ParseSTREAMINFO fix + zero live-DMA PLL switches + Mod 18/boost/Mod 54 fixes), Loop Setting toggle, Mod 40 Album sort, and About 3.0.25 passed.", flush=True)
            elif gapless_v4:
                assert image[0x9D09C:0x9D0BC] == "Software:3.0.24\x00".encode("utf-16le")
                assert image[0x9D0BC:0x9D0D4] == "软件版本:3.0.24\x00".encode("utf-16le")
                print("0324 V3.0.0 zero-click 3-buf PCM FIFO gapless (zero live-DMA PLL switches, Mod 18/boost/Mod 54 fixes), Loop Setting toggle, Mod 40 Album sort, and About 3.0.24 passed.", flush=True)
            else:
                assert image[0x9D09C:0x9D0BC] == "Software:3.0.23\x00".encode("utf-16le")
                assert image[0x9D0BC:0x9D0D4] == "软件版本:3.0.23\x00".encode("utf-16le")
                print("0323 V3.0.0 3-buf PCM FIFO gapless, Loop Setting toggle, full Mod 40 Album sort (zero self-overwrite), and Mod 32 About 3.0.23 passed.", flush=True)
        else:
            assert image[0x9D09C:0x9D0BC] == "Software:3.0.22\x00".encode("utf-16le")
            assert image[0x9D0BC:0x9D0D4] == "软件版本:3.0.22\x00".encode("utf-16le")
            print("0322 V3.0.0 3-buffer PCM FIFO gapless, zero-SPI-load hot-swap, Mod 40 Album TrackNumber sort, and Mod 32 About version passed.", flush=True)
    else:
        print("0321 V3.0.0 album gapless playback (FLAC last-frame fix, live-DMA EOF, hot B-core reuse, re-clock & fallbacks) passed.", flush=True)
