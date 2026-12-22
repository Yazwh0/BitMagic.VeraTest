// Bus test bench: runs VERA's 25MHz clock and a 65C02 bus at 8MHz, driven by scripts.
//
//   obj_bus/Vtb_bus <script> [<script>...]
//
// Script lines (numbers are hex, # starts a comment):
//   w <addr> <value>      a CPU write cycle. addr is $9F20-$9F3F or just the register, 00-1F
//   r <addr> [<value>]    a CPU read cycle. With a value, it's checked and a mismatch is a failure
//   cpu <MHz>             the CPU clock for what follows, 8 by default (the X16's), for checking how fast VERA can be
//                         driven. 'idle' and 'gap' count cycles at this speed
//   gap <n>               CPU cycles with no VERA access before each access (default 3, as for sta/lda abs)
//   idle <n>              n CPU cycles with no VERA access
//   skew <ns>             delay the CPU clock by this many nanoseconds (decimal), to move it against VERA's clock
//   mark                  start counting CPU cycles for 'at' from here
//   at <n>                idle until n CPU cycles after the mark (decimal). An access straight after, with gap 0,
//                         is on that cycle. It's an error if that cycle has already gone
//   vsync                 idle until vsync starts
//   sync <n>              line the CPU's cycles up with VERA's beam: wait for VERA to start the first dot of line 0,
//                         start a CPU cycle on that clock edge, then idle n cycles (decimal, at 8MHz 3.125 dots each).
//                         For starting from an emulator snapshot taken n cycles into its frame
//   capture               start capturing the next whole frame now, rather than at 'frame', so it can be one the
//                         accesses that follow are made during. 'frame' then waits for it and writes it
//   frame <file.ppm>      idle until the next whole frame has been drawn, and write it (640x480, 4 bits a channel)
//   video <file> <clocks> record VERA's video pins (RGB, or luma, chroma and sync in the composite modes) for that
//                         many clocks, and write a hash of each 3,200 clocks (two NTSC lines), one a line. For
//                         comparing one VERA with another where there's no VGA frame to capture
//   reads <file>          write the value of every read made so far, checked or not, one a line
//   audio <file>          write the audio VERA has sent since the start: one line per I2S word, "L" or "R" and the
//                         word in hex. For comparing one VERA's audio with another's
//   vram <file>           load 128K of VRAM, and the palette and sprite attributes from it, straight into the RTL
//   poke <file>           set state that can't be reached over the bus: lines of 'fx_cache <hex>', 'fx_accumulator <hex>'
//   signal <name> <value> check a signal inside VERA (hex), e.g. 'signal fpga_boot_image_r 2'. A mismatch is a failure,
//                         as is a name this VERA doesn't have. The name is from top.v, or deeper with dots
//   watch <file> <line> <x> <clocks> <signal>...
//                         from when VERA's beam (video_vga's x_counter and y_counter) next reaches x on that line, write
//                         the signals' values (hex, named as for 'signal') every clock for that many clocks, one a line
//                         with y and x first. Logged as the clock runs, so follow it with something that runs it on
//   print <text>          print a line
// File names are relative to the script. Exits 1 if any read didn't match, or on an error.
//
// Bus timing, from the start of a cycle (phi2 falling): address and chip select at +30ns, phi2 rises half way through,
// write data 25ns after that, phi2 falls at the end of the cycle (read data is sampled just before), address and data
// released 10ns into the next cycle. VERA sees phi2 through its read and write strobes, as on the X16.

#include "Vtb_bus.h"
#include "verilated.h"
#include "verilated_vpi.h"

#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <cstdio>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

typedef uint64_t ps_t;

static const ps_t ClockHalf = 20000;   // 25MHz
static ps_t Cycle = 125000;            // CPU cycle, 8MHz unless changed with 'cpu'

// 65C02 bus timing within a cycle (W65C02S datasheet, which allows up to 14MHz)
static const ps_t AddressSetup = 30000; // address valid, from phi2 falling
static const ps_t DataSetup = 25000;    // write data valid, from phi2 rising
static const ps_t Hold = 10000;         // address and data held after phi2 falls

static Vtb_bus* tb;
static ps_t now = 0;

// Verilator's VPI (used by 'signal') asks for the time
double sc_time_stamp() { return (double)now; }
static ps_t nextEdge = ClockHalf;
static ps_t cycleStart = 0;
static int gap = 3;
static const ps_t FrameTime = 800ull * 525 * ClockHalf * 2;   // one frame
static int failures = 0;
static uint64_t cpuCycles = 0;
static uint64_t markCycle = 0;

// frame capture: 800x525 samples from the start of vsync
static bool vsyncPrev = true;
static bool vsyncSeen = false;
static bool capturing = false;
static bool captureArmed = false;
static bool captureEarly = false;      // started by 'capture', so 'frame' doesn't start another

// 'sync': the clock edge VERA started the first dot of line 0 on
static bool frameStartSeen = false;
static ps_t frameStartTime = 0;
static std::vector<uint16_t> frame;

// audio capture: VERA's I2S output, decoded on each rising edge of BCK into words, a word ending when LRCK changes
static bool bckPrev = false, lrckPrev = false;
static uint64_t audioShift = 0;
static int audioBits = 0;
static std::vector<std::pair<bool, uint64_t>> audioWords;

// every read the script made, checked or not, for comparing one VERA with another (reads, below)
static std::vector<std::pair<uint16_t, uint8_t>> readLog;

static void captureAudio()
{
    bool bck = tb->audio_bck;
    if (bck && !bckPrev)
    {
        bool lrck = tb->audio_lrck;
        if (lrck != lrckPrev && audioBits)
        {
            audioWords.push_back({lrckPrev, audioShift});
            audioShift = 0;
            audioBits = 0;
        }
        lrckPrev = lrck;
        if (audioBits < 32)     // the sample is at the start of the word (a 0, then 24 bits), the rest is padding
            audioShift = (audioShift << 1) | (tb->audio_data & 1);
        audioBits++;
    }
    bckPrev = bck;
}

// video pin capture, hashed (FNV-1a) a block at a time
static bool videoCapturing = false;
static uint64_t videoClocks = 0, videoHash = 0;
static std::vector<uint64_t> videoHashes;

static void captureVideo()
{
    if (!videoCapturing)
        return;
    if (videoClocks % 3200 == 0)
    {
        if (videoClocks)
            videoHashes.push_back(videoHash);
        videoHash = 1469598103934665603ull;
    }
    uint32_t pins = (tb->vga_r << 10) | (tb->vga_g << 6) | (tb->vga_b << 2) | (tb->vga_hsync << 1) | tb->vga_vsync;
    for (int i = 0; i < 2; i++)
    {
        videoHash ^= (pins >> (8 * i)) & 0xFF;
        videoHash *= 1099511628211ull;
    }
    videoClocks++;
}

// 'watch': signals logged every clock for a stretch of the beam
static std::string watchPath;
static int watchLine = -1, watchX = 0, watchLeft = 0;
static std::vector<std::string> watchNames;
static std::vector<vpiHandle> watchHandles;
static FILE* watchFile = nullptr;

static void captureWatch()
{
    int x = tb->tb_bus__DOT__top__DOT__video_vga__DOT__x_counter;
    int y = tb->tb_bus__DOT__top__DOT__video_vga__DOT__y_counter;
    if (!watchFile)
    {
        if (watchLine < 0 || x != watchX || y != watchLine)
            return;
        watchFile = fopen(watchPath.c_str(), "w");
        if (!watchFile)
            throw std::runtime_error("can't write " + watchPath);
        fprintf(watchFile, "y x");
        for (auto& n : watchNames)
            fprintf(watchFile, " %s", n.c_str());
        fprintf(watchFile, "\n");
    }
    fprintf(watchFile, "%d %d", y, x);
    for (auto h : watchHandles)
    {
        s_vpi_value v;
        v.format = vpiIntVal;
        vpi_get_value(h, &v);
        fprintf(watchFile, " %X", (unsigned)v.value.integer);
    }
    fprintf(watchFile, "\n");
    if (--watchLeft == 0)
    {
        fclose(watchFile);
        watchFile = nullptr;
        watchLine = -1;
        printf("wrote %s\n", watchPath.c_str());
    }
}

static void onPosedge()
{
    captureAudio();
    captureVideo();
    captureWatch();
    bool vsync = tb->vga_vsync;
    bool vsyncStart = vsyncPrev && !vsync;
    vsyncPrev = vsync;

    if (vsyncStart)
        vsyncSeen = true;

    if (!frameStartSeen && tb->tb_bus__DOT__top__DOT__video_vga__DOT__x_counter == 0 &&
        tb->tb_bus__DOT__top__DOT__video_vga__DOT__y_counter == 0)
    {
        frameStartSeen = true;
        frameStartTime = now;
    }

    if (captureArmed && vsyncStart)
    {
        captureArmed = false;
        capturing = true;
        frame.clear();
    }

    if (capturing)
    {
        frame.push_back((tb->vga_r << 8) | (tb->vga_g << 4) | tb->vga_b);
        if (frame.size() == 800 * 525)
            capturing = false;
    }
}

// run the clock up to time t. Inputs set after this take effect at t.
static void advanceTo(ps_t t)
{
    while (nextEdge <= t)
    {
        now = nextEdge;
        tb->clk = !tb->clk;
        tb->eval();
        if (tb->clk)
            onPosedge();
        nextEdge += ClockHalf;
    }
    now = t;
}

static void release()
{
    advanceTo(cycleStart + Hold);
    tb->cs_n = 1;
    tb->d_oe = 0;
    tb->a = 0;
    tb->eval();
}

static void idleCycle()
{
    release();
    cycleStart += Cycle;
    cpuCycles++;
}

static uint8_t access(bool write, int reg, uint8_t value)
{
    for (int i = 0; i < gap; i++)
        idleCycle();

    release();

    advanceTo(cycleStart + std::min(AddressSetup, Cycle / 2 - 1000));
    tb->a = reg;
    tb->cs_n = 0;
    tb->eval();

    advanceTo(cycleStart + Cycle / 2);  // phi2 rises
    if (write)
        tb->wr_n = 0;
    else
        tb->rd_n = 0;
    tb->eval();

    if (write)
    {
        advanceTo(cycleStart + Cycle / 2 + std::min(DataSetup, Cycle / 2 - 1000));
        tb->d_wr = value;
        tb->d_oe = 1;
        tb->eval();
    }

    advanceTo(cycleStart + Cycle - 1);
    uint8_t read = tb->d_rd;

    advanceTo(cycleStart + Cycle);  // phi2 falls
    tb->wr_n = 1;
    tb->rd_n = 1;
    tb->eval();

    cycleStart += Cycle;
    cpuCycles++;
    return read;
}

static std::string dirOf(const std::string& path)
{
    auto i = path.find_last_of("/\\");
    return i == std::string::npos ? "" : path.substr(0, i + 1);
}

static std::string resolve(const std::string& base, const std::string& file)
{
    return !file.empty() && (file[0] == '/' || (file.size() > 1 && file[1] == ':')) ? file : base + file;
}

static int regOf(const std::string& text)
{
    unsigned v = std::stoul(text, nullptr, 16);
    if (v >= 0x9f20 && v <= 0x9f3f)
        return v - 0x9f20;
    if (v <= 0x1f)
        return v;
    throw std::runtime_error("not a VERA register: " + text);
}

static void loadVram(const std::string& path)
{
    std::ifstream f(path, std::ios::binary);
    std::vector<uint8_t> v((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
    if (v.size() != 0x20000)
        throw std::runtime_error(path + " isn't 128K");

    auto word = [&](int i) { return (uint32_t)v[i] | (uint32_t)v[i + 1] << 8 | (uint32_t)v[i + 2] << 16 | (uint32_t)v[i + 3] << 24; };

    for (int i = 0; i < 16384; i++)
    {
        tb->tb_bus__DOT__top__DOT__vram_if__DOT__main_ram__DOT__blk10[i] = word(i * 4);
        tb->tb_bus__DOT__top__DOT__vram_if__DOT__main_ram__DOT__blk32[i] = word(0x10000 + i * 4);
    }
    for (int i = 0; i < 256; i++)
    {
        tb->tb_bus__DOT__top__DOT__palette_ram__DOT__mem[i] = v[0x1fa00 + i * 2] | v[0x1fa00 + i * 2 + 1] << 8;
        tb->tb_bus__DOT__top__DOT__sprite_attr_ram__DOT__mem[i] = word(0x1fc00 + i * 4);
    }
    tb->eval();
}

static void poke(const std::string& path)
{
    std::ifstream f(path);
    std::string name, value;
    while (f >> name >> value)
    {
        uint32_t v = std::stoul(value, nullptr, 16);
        if (name == "fx_cache")
            tb->tb_bus__DOT__top__DOT__addr_data__DOT__ib_cache32_r = v;
        else if (name == "fx_accumulator")
        {
            tb->tb_bus__DOT__top__DOT__addr_data__DOT__mult_accum__DOT__i_mult16x16__DOT__mac__DOT__rQ = v >> 16;
            tb->tb_bus__DOT__top__DOT__addr_data__DOT__mult_accum__DOT__i_mult16x16__DOT__mac__DOT__rS = v & 0xffff;
        }
        else
            throw std::runtime_error("unknown poke: " + name);
    }
    tb->eval();
}

static void writeFrame(const std::string& path)
{
    // vsync starts at line 490, so visible line y is (y + 35) lines in
    FILE* f = fopen(path.c_str(), "w");
    if (!f)
        throw std::runtime_error("can't write " + path);
    fprintf(f, "P3\n640 480\n15\n");
    for (int y = 0; y < 480; y++)
        for (int x = 0; x < 640; x++)
        {
            uint16_t p = frame[(y + 35) * 800 + x];
            fprintf(f, "%d %d %d\n", (p >> 8) & 15, (p >> 4) & 15, p & 15);
        }
    fclose(f);
}

static void run(const std::string& script)
{
    std::ifstream f(script);
    if (!f)
        throw std::runtime_error("can't open " + script);

    auto base = dirOf(script);
    std::string line;
    int lineNumber = 0;

    while (std::getline(f, line))
    {
        lineNumber++;
        auto hash = line.find('#');
        if (hash != std::string::npos)
            line = line.substr(0, hash);

        std::istringstream in(line);
        std::string cmd;
        if (!(in >> cmd))
            continue;

        std::string a, b;
        in >> a >> b;

        if (cmd == "w")
            access(true, regOf(a), std::stoul(b, nullptr, 16));
        else if (cmd == "r")
        {
            uint8_t v = access(false, regOf(a), 0);
            readLog.push_back({(uint16_t)std::stoul(a, nullptr, 16), v});
            if (!b.empty() && b != "?" && v != std::stoul(b, nullptr, 16))
            {
                printf("%s:%d: read %s gave %02X, expected %s\n", script.c_str(), lineNumber, a.c_str(), v, b.c_str());
                failures++;
            }
            else if (b == "?")
                printf("%s:%d: read %s = %02X\n", script.c_str(), lineNumber, a.c_str(), v);
        }
        else if (cmd == "cpu")
        {
            double mhz = std::stod(a);
            if (mhz < 1 || mhz > 20)
                throw std::runtime_error(script + ":" + std::to_string(lineNumber) + ": CPU speed should be 1 to 20MHz");
            Cycle = (ps_t)(1000000.0 / mhz + 0.5);
        }
        else if (cmd == "gap")
            gap = std::stoi(a);
        else if (cmd == "skew")
        {
            release();
            cycleStart += (ps_t)(std::stod(a) * 1000);
        }
        else if (cmd == "mark")
            markCycle = cpuCycles;
        else if (cmd == "at")
        {
            uint64_t target = markCycle + std::stoull(a);
            if (cpuCycles > target)
                throw std::runtime_error(script + ":" + std::to_string(lineNumber) + ": cycle " + a + " has already gone, it's " +
                    std::to_string(cpuCycles - markCycle) + " (is gap 0?)");
            while (cpuCycles < target)
                idleCycle();
        }
        else if (cmd == "idle")
            for (int i = 0, n = std::stoi(a); i < n; i++)
                idleCycle();
        else if (cmd == "vsync")
        {
            vsyncSeen = false;
            for (ps_t start = cycleStart; !vsyncSeen; idleCycle())
                if (cycleStart - start > FrameTime * 2)
                    throw std::runtime_error(script + ":" + std::to_string(lineNumber) + ": no vsync, is the video output on?");
        }
        else if (cmd == "sync")
        {
            frameStartSeen = false;
            for (ps_t start = cycleStart; !frameStartSeen; idleCycle())
                if (cycleStart - start > FrameTime * 2)
                    throw std::runtime_error(script + ":" + std::to_string(lineNumber) + ": VERA's beam never reached line 0");

            // nothing is on the bus while idle, so the cycles can be moved on to start from that edge
            ps_t target = frameStartTime + std::stoull(a) * Cycle;
            while (target < cycleStart)
                target += FrameTime;
            cycleStart = target;
        }
        else if (cmd == "capture")
        {
            captureArmed = true;
            capturing = false;
            captureEarly = true;
        }
        else if (cmd == "frame")
        {
            if (!captureEarly)
            {
                captureArmed = true;
                capturing = false;
            }
            captureEarly = false;
            for (ps_t start = cycleStart; captureArmed || capturing; idleCycle())
                if (cycleStart - start > FrameTime * 3)
                    throw std::runtime_error(script + ":" + std::to_string(lineNumber) + ": no vsync, is the video output on?");
            writeFrame(resolve(base, a));
            printf("wrote %s\n", resolve(base, a).c_str());
        }
        else if (cmd == "video")
        {
            uint64_t clocks = std::stoull(b);
            videoCapturing = true;
            videoClocks = 0;
            videoHashes.clear();
            while (videoClocks < clocks)
                idleCycle();
            videoCapturing = false;
            videoHashes.push_back(videoHash);
            FILE *f = fopen(resolve(base, a).c_str(), "w");
            if (!f)
                throw std::runtime_error("can't write " + resolve(base, a));
            for (auto h : videoHashes)
                fprintf(f, "%016llx\n", (unsigned long long)h);
            fclose(f);
            printf("wrote %s (%zu blocks)\n", resolve(base, a).c_str(), videoHashes.size());
        }
        else if (cmd == "reads")
        {
            FILE *f = fopen(resolve(base, a).c_str(), "w");
            if (!f)
                throw std::runtime_error("can't write " + resolve(base, a));
            for (auto &r : readLog)
                fprintf(f, "%04X %02X\n", r.first, r.second);
            fclose(f);
        }
        else if (cmd == "audio")
        {
            FILE *f = fopen(resolve(base, a).c_str(), "w");
            if (!f)
                throw std::runtime_error("can't write " + resolve(base, a));
            for (auto &w : audioWords)
                fprintf(f, "%c %llx\n", w.first ? 'R' : 'L', (unsigned long long)w.second);
            fclose(f);
            printf("wrote %s (%zu words)\n", resolve(base, a).c_str(), audioWords.size());
        }
        else if (cmd == "vram")
            loadVram(resolve(base, a));
        else if (cmd == "poke")
            poke(resolve(base, a));
        else if (cmd == "signal")
        {
            advanceTo(cycleStart);  // the clock only runs on to the next access otherwise, so catch up to now
            std::string name = "TOP.tb_bus.top." + a;
            vpiHandle h = vpi_handle_by_name((PLI_BYTE8*)name.c_str(), nullptr);
            if (!h)
            {
                printf("%s:%d: this VERA has no signal %s\n", script.c_str(), lineNumber, a.c_str());
                failures++;
                continue;
            }
            s_vpi_value v;
            v.format = vpiIntVal;
            vpi_get_value(h, &v);
            if ((unsigned)v.value.integer != std::stoul(b, nullptr, 16))
            {
                printf("%s:%d: signal %s is %X, expected %s\n", script.c_str(), lineNumber, a.c_str(), (unsigned)v.value.integer, b.c_str());
                failures++;
            }
        }
        else if (cmd == "watch")
        {
            // watch <file> <line> <x> <clocks> <signal>...
            advanceTo(cycleStart);  // the clock only runs on to the next access otherwise, so catch up to now
            std::istringstream rest(line.substr(line.find("watch") + 5));
            std::string file, name;
            int clocks;
            rest >> file >> watchLine >> watchX >> clocks;
            watchPath = resolve(base, file);
            watchLeft = clocks;
            watchNames.clear();
            watchHandles.clear();
            while (rest >> name)
            {
                std::string full = "TOP.tb_bus.top." + name;
                vpiHandle h = vpi_handle_by_name((PLI_BYTE8*)full.c_str(), nullptr);
                if (!h)
                    throw std::runtime_error(script + ":" + std::to_string(lineNumber) + ": this VERA has no signal " + name);
                watchNames.push_back(name);
                watchHandles.push_back(h);
            }
        }
        else if (cmd == "print")
            printf("%s\n", line.substr(line.find("print") + 6).c_str());
        else
            throw std::runtime_error(script + ":" + std::to_string(lineNumber) + ": unknown command " + cmd);
    }
}

int main(int argc, char** argv)
{
    Verilated::commandArgs(argc, argv);
    setvbuf(stdout, nullptr, _IONBF, 0);
    tb = new Vtb_bus;

    tb->clk = 0;
    tb->cs_n = 1;
    tb->rd_n = 1;
    tb->wr_n = 1;
    tb->d_oe = 0;
    tb->eval();

    try
    {
        // let VERA come out of its power-on reset (128 clocks) before anything is written
        while (tb->tb_bus__DOT__top__DOT__reset)
            idleCycle();
        for (int i = 0; i < 4; i++)
            idleCycle();

        for (int i = 1; i < argc; i++)
            if (argv[i][0] != '+')
                run(argv[i]);
    }
    catch (const std::exception& e)
    {
        fprintf(stderr, "error: %s\n", e.what());
        return 1;
    }

    printf("%llu CPU cycles (%.3f ms), %d failed reads\n", (unsigned long long)cpuCycles, cycleStart / 1e9, failures);
    tb->final();
    delete tb;
    return failures ? 1 : 0;
}
