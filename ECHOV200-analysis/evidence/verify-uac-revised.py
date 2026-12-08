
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
    UC_ARM_REG_R3, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_FP,
    UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_PRIMASK,
)
from patch_echo_uac_multiformat import (
    DMA_BUFFER_192, MODULE_RECORD, MODULE9_RECORD, PROFILE_V200, PROFILE_V300,
)

if "firmware_path" not in globals():
    firmware_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("UAC-96-high-speed-revised/ECHOV200.IMG")
image = firmware_path.read_bytes()
base = unpack_from("<I", image, 0x200)[0]
load, run_address, length = unpack_from("<III", image, MODULE_RECORD)
if run_address == PROFILE_V200.code_base:
    profile = PROFILE_V200
    is_v300 = False
elif run_address == PROFILE_V300.code_base:
    profile = PROFILE_V300
    is_v300 = True
else:
    raise ValueError(f"Unsupported module 11 runtime address: 0x{run_address:08X}")

m10 = profile.m10
m11 = profile.m11
ram = profile.ram
dma_ram = profile.dma_ram

revision = unpack_from("<H", image, profile.foff(0x8084C))[0]
rev_minor = revision & 0xFF
assert revision in (
    0x0206, 0x0207, 0x0208, 0x0209, 0x0210, 0x0211, 0x0212, 0x0213, 0x0214, 0x0215, 0x0216,
    0x0306, 0x0307, 0x0308, 0x0309, 0x0310, 0x0311, 0x0312, 0x0313, 0x0314, 0x0315, 0x0316,
), hex(revision)
rate_192 = rev_minor >= 0x08
pcm_32 = rev_minor >= 0x10
host_volume = rev_minor >= 0x12
rate_441 = rev_minor >= 0x13
stable_audio = rev_minor >= 0x14
five_rates = rev_minor >= 0x15
format_display = rev_minor >= 0x16

cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M3)
cpu.mem_map(0x03000000, 0x100000)
cpu.mem_map(0x40030000, 0x1000)
cpu.mem_map(0x60080000, 0x10000)
mod00_code_size = 179136 if is_v300 else 178416
mod00_data_offset = 0x5938C if is_v300 else 0x590BC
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
FN_HELPER_EC74 = 0x0306EF28 if is_v300 else 0x0306EC74
FN_DAC_HELPER_2 = 0x0306133A if is_v300 else 0x030610CE
FN_DAC_I2C_WRITE = 0x0306116C if is_v300 else 0x03060F00
FN_AUDIO_RESUME = 0x03066E9C if is_v300 else 0x03066BA0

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
        hs_length = 336 if pcm_32 else 290 if rate_192 else 198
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
    expected_mps=196 if hs_speed else 192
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
    alternates=((3,16,388,3),(4,24,300,2)) if rate>=176400 else ((1,16,196,3),(2,24,294,3))
    if pcm_32:
        alternates += ((5,32,392,2),)
    for host_alt,bits,mps,interval in alternates:
        request(1,11,host_alt,1)
        mode=hs_mode_id(bits, rate)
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
            rx(wire(samples,bits),mps)
            assert word(CTRL)&0x30000000==0x10000000
            cpu.reg_write(UC_ARM_REG_FP,ram(0x03024b5c))
            execute(m10(0x0307f6f8),USB+0x840,stop=m10(0x0307f710))
            assert word(SIZE)==0x80000+mps and word(CTRL)>>31
        expected=converted(gold,bits)
        assert read(RING,len(expected))==expected and word(STATE+0x14)==len(expected)
        assert rate<=48000 or len(expected)>=2048
        print(f"HS core: {bits}/{rate}, {transactions} consecutive transfers, PCM alignment and DMA format passed.",flush=True)
        if rate>48000 and bits>=24:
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
request(1,11,6 if pcm_32 else 5 if rate_192 else 3,1)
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
rx(bytes(288),294)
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
        request(1,11,5,1)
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
    request(1,11,4,1)
    poll()
    execute(m11(0x0307ff56))
    if rev_minor >= 0x09:
        # An odd 49-frame packet crosses the ring end after its first frame.
        start = 0x8ff8
        samples = [(-1)**i * (0x1234ff - 0x101 * i) for i in range(98)]
        payload = wire(samples, 24)
        expected = converted(samples, 24)
        put(STATE+0x14, start, start)
        rx(payload, 300)
        end = len(expected) - 8
        assert word(STATE+0x14) == end
        assert read(RING+start, 8) + read(RING, end) == expected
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
    request(1,11,5,1)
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
    if is_v300:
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
    fn_ui_set_flag = 0x03068c18 if is_v300 else 0x0306891c
    fn_ui_check_clear = 0x03068c34 if is_v300 else 0x03068938
    fn_usb_win_paint = 0x030820a2 if is_v300 else 0x03081b56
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
        raw = read(r(2), 40)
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

    def run_ui_tick(tick):
        put(0x03022330, tick)
        ui_events.clear()
        execute(fn_usb_win_paint)
        return list(ui_events)

    # 1. Initial idle full redraw -> draws 0xE3 ("USB音频解码"); subsequent idle tick draws nothing.
    setup_ui_env(dac_mode=1, fg=0xFFFF, bg=0x528A)
    put(STATE, 0)
    put(STATE + 0x38, 0)
    put(MUSIC + 8, 0)
    put(MUSIC + 0x9c, 0)
    put(0x0302f700, 0, 0, 0)
    ui_flags.clear()
    ui_flags.add(0x26)
    ev = run_ui_tick(100)
    ui_flags.discard(0x26)
    assert ("clear", 0x64, 6, 0x16c, 0x16, 0x528A) in ev, ev
    assert ("loc", 0x70, 6, 0x108, 0x10, 2, 0xe3, 0xFFFF, 0x528A) in ev, ev
    assert not any(e[0] == "text" for e in ev), ev
    assert half(0x030228d4) == 0x1234 and half(0x030228d6) == 0x5678
    ev2 = run_ui_tick(101)
    assert not any(e[0] in ("clear", "loc", "text") for e in ev2), ev2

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
            (0x70, 6, 0x177, 0x15),
            (0x70, 6, 0x177, 0x15),
            label,
            2,
            1,
            0xFFFF,
            0x528A,
        ) in ev, (bits, rate, ev)
        assert any(e[0] == "reel" for e in ev), (bits, rate, ev)
        tick_num += 1
        ev_same = run_ui_tick(tick_num)
        assert not any(e[0] in ("clear", "loc", "text") for e in ev_same), ev_same
        tick_num += 9

    # 3. Brief silence hold (< 100 ticks) then expire at 100 ticks -> revert to 0xE3.
    put(STATE, 1)
    put(STATE + 0x38, 1)
    put(MUSIC + 8, 192000)
    put(MUSIC + 0x9c, 32)
    run_ui_tick(1000)
    put(STATE + 0x38, 0)
    ev_hold = run_ui_tick(1050)
    assert not any(e[0] in ("clear", "loc", "text") for e in ev_hold), ev_hold
    ev_expire = run_ui_tick(1100)
    assert ("clear", 0x64, 6, 0x16c, 0x16, 0x528A) in ev_expire, ev_expire
    assert ("loc", 0x70, 6, 0x108, 0x10, 2, 0xe3, 0xFFFF, 0x528A) in ev_expire, ev_expire

    # 4. Immediate revert to 0xE3 when STATE[0] transitions to 3, 2, or 0.
    for stop_state in (3, 2, 0):
        put(STATE, 1)
        put(STATE + 0x38, 1)
        run_ui_tick(1200)
        put(STATE, stop_state)
        put(STATE + 0x38, 0)
        ev_stop = run_ui_tick(1201)
        assert ("loc", 0x70, 6, 0x108, 0x10, 2, 0xe3, 0xFFFF, 0x528A) in ev_stop, (stop_state, ev_stop)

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
    assert any(e[0] == "text" and e[3] == "32bit / 192kHz" for e in ev_after_vol), ev_after_vol

    # With 0x26 full redraw flag while playing: draws "32bit / 192kHz" directly once (never flashes 0xE3)
    # and preserves LCD_CTX fg/bg for the subsequent charging-mode text.
    ui_flags.add(0x26)
    ev_full = run_ui_tick(1310)
    ui_flags.discard(0x26)
    assert ev_full.count(("clear", 0x64, 6, 0x16c, 0x16, 0x528A)) == 1, ev_full
    assert [e for e in ev_full if e[0] == "text"][0][3] == "32bit / 192kHz", ev_full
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
        assert any(e[0] == "text" and e[3] == "32bit / 192kHz" for e in ev_after_chg), ev_after_chg

        # 5c. V3.0.0 Stellar Green theme (theme=2): full redraw + reel animation without top-bar flicker.
        setup_ui_env(dac_mode=1, theme=2, fg=0xFFFF, bg=0x11E6)
        ui_flags.add(0x26)
        ev_green = run_ui_tick(1330)
        ui_flags.discard(0x26)
        assert ev_green.count(("clear", 0x64, 6, 0x16c, 0x16, 0x11E6)) == 1, ev_green
        assert any(e[0] == "text" and e[3] == "32bit / 192kHz" and e[6:8] == (0xFFFF, 0x11E6) for e in ev_green), ev_green
        assert any(e[0] == "loc" and e[6] == 0xeb and e[2] == 0x28 for e in ev_green), ev_green
        assert any(e[0] == "reel" and e[3] == 0x3d for e in ev_green), ev_green
        ev_green_next = run_ui_tick(1340)
        assert not any(e[0] in ("clear", "loc", "text") for e in ev_green_next), ev_green_next
        assert any(e[0] == "reel" and e[3] == 0x3d for e in ev_green_next), ev_green_next

    # 6. Non-DAC USB Data mode -> does not touch DISPLAY_CACHE or draw format text.
    put(0x0302f700, 0x11223344)
    setup_ui_env(dac_mode=0)
    ui_flags.add(0x26)
    ev_data = run_ui_tick(1400)
    assert word(0x0302f700) == 0x11223344
    assert not any(e[0] == "text" for e in ev_data), ev_data
    print("Module 9 USB DAC top-bar format display verification passed across all 15 formats and UI transitions.", flush=True)
