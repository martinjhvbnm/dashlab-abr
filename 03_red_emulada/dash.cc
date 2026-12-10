/*
 * dash.cc
 * Red emulada de DASHLab en NS-3 (modo tiempo real). Conecta las interfaces físicas del
 * servidor y del cliente mediante EmuFdNetDevice y dos routers unidos por un enlace P2P
 * cuya tasa sigue una traza de ancho de banda, con tráfico UDP de fondo y colas TBF.
 * Cada repetición (Run) usa una semilla distinta y empieza la traza en un punto aleatorio.
 *
 * Se compila en scratch/ de NS-3 y se lanza con el script dashlab-ns3.
 */
#include "ns3/core-module.h"
#include "ns3/network-module.h"
#include "ns3/internet-module.h"
#include "ns3/fd-net-device-module.h"
#include "ns3/point-to-point-module.h"
#include "ns3/point-to-point-net-device.h"
#include "ns3/traffic-control-module.h"
#include "ns3/applications-module.h"
#include "ns3/csma-module.h"

#include <algorithm>
#include <cstdint>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

using namespace ns3;
NS_LOG_COMPONENT_DEFINE("DashFdTwoRoutersBackground");

struct TraceSample { double time; double rateMbps; };

static std::ofstream gCsv;
static uint64_t gReceivedBytes = 0;
static uint64_t gLastBytes = 0;
static double gLastSampleTime = 0.0;
static double gConfiguredRateMbps = 10.0;

// Tráfico de fondo proporcional a la traza
static Ptr<Application> gBgApp;
static double gBgFraction = 0.10;
static double gBgRateMbps = 0.0;
// El fondo va a ráfagas; durante el "encendido" emite a gBgPeak veces la tasa media
static double gBgPeak = 1.0;

static void CountReceivedPacket(Ptr<const Packet> packet)
{
    gReceivedBytes += packet->GetSize();
}

static void ApplyTraceRate(Ptr<PointToPointNetDevice> leftDevice,
                           Ptr<PointToPointNetDevice> rightDevice,
                           Ptr<QueueDisc> leftQueue,
                           Ptr<QueueDisc> rightQueue,
                           double rateMbps,
                           double sampleTime)
{
    DataRate rate(static_cast<uint64_t>(rateMbps * 1000000.0));
    leftDevice->SetDataRate(rate);
    rightDevice->SetDataRate(rate);
    leftQueue->SetAttribute("Rate", DataRateValue(rate));
    rightQueue->SetAttribute("Rate", DataRateValue(rate));
    gConfiguredRateMbps = rateMbps;

    // El fondo sigue a la traza (FailSafe: si falla, no aborta la emulación)
    if (gBgApp && gBgFraction > 0.0)
    {
        const double bg = std::max(rateMbps * gBgFraction, 0.001);          // media
        if (gBgApp->SetAttributeFailSafe("DataRate",
                DataRateValue(DataRate(static_cast<uint64_t>(bg * gBgPeak * 1000000.0)))))  // pico
            gBgRateMbps = bg;
    }

    std::cout << std::fixed << std::setprecision(3)
              << "[TRAZA HSDPA] t_traza=" << sampleTime
              << " s | t_sim=" << Simulator::Now().GetSeconds()
              << " s | tasa configurada=" << rateMbps << " Mbps | fondo="
              << gBgRateMbps << " Mbps" << std::endl;
}

static void SampleThroughput()
{
    const double now = Simulator::Now().GetSeconds();
    const double elapsed = now - gLastSampleTime;
    if (elapsed <= 0.0)
    {
        Simulator::Schedule(Seconds(1.0), &SampleThroughput);
        return;
    }

    uint64_t intervalBytes = gReceivedBytes - gLastBytes;
    double throughputMbps = (static_cast<double>(intervalBytes) * 8.0) /
                            (elapsed * 1000000.0);

    gCsv << std::fixed << std::setprecision(3)
         << now << ',' << gConfiguredRateMbps << ',' << gBgRateMbps << ','
         << throughputMbps << ',' << intervalBytes << '\n';
    gCsv.flush();

    std::cout << std::fixed << std::setprecision(3)
              << "[MEDICION] t=" << now
              << " s | tasa configurada=" << gConfiguredRateMbps
              << " Mbps | throughput recibido agregado=" << throughputMbps
              << " Mbps | bytes=" << intervalBytes << std::endl;

    gLastBytes = gReceivedBytes;
    gLastSampleTime = now;
    Simulator::Schedule(Seconds(1.0), &SampleThroughput);
}

int main(int argc, char* argv[])
{
    std::string deviceLeft = "eth0";
    std::string deviceRight = "eth1";
    std::string dataRate = "10Mbps";
    std::string delay = "2ms";
    std::string traceFile = "traces/hsdpa.txt";
    std::string csvFile = "results/hsdpa_throughput.csv";

    // Activar/desactivar la traza desde la línea de comandos.
    bool useTrace = true;
    double noTraceDuration = 300.0;

    // Traza en bucle hasta Duration, fondo proporcional y cola configurable
    bool loopTrace = true;
    double duration = 900.0;
    double backgroundFraction = 0.10;
    uint32_t queuePackets = 100;

    // Cada repetición usa un Run distinto -> red distinta pero reproducible
    uint32_t run = 1;              // número de repetición (1, 2, 3, ... 30)
    bool randomStart = true;       // empezar la traza en un punto aleatorio
    double bgOnMean = 2.0;         // duración media de cada ráfaga de fondo (s)
    double bgOffMean = 2.0;        // duración media de cada pausa del fondo (s); 0 = fondo constante

    std::string backgroundRate = "1Mbps";
    uint32_t backgroundPacketSize = 1200;
    uint16_t backgroundPort = 50000;

    CommandLine cmd(__FILE__);
    cmd.AddValue("deviceLeft", "Interfaz física hacia PC1", deviceLeft);
    cmd.AddValue("deviceRight", "Interfaz física hacia PC2", deviceRight);
    cmd.AddValue("DataRate", "Tasa inicial del enlace principal", dataRate);
    cmd.AddValue("Delay", "Retardo del enlace principal", delay);
    cmd.AddValue("TraceFile", "Archivo de traza HSDPA", traceFile);
    cmd.AddValue("CsvFile", "Archivo CSV de mediciones", csvFile);
    cmd.AddValue("UseTrace", "1=aplicar traza HSDPA, 0=no aplicar traza", useTrace);
    cmd.AddValue("NoTraceDuration", "Duración en segundos sin traza", noTraceDuration);
    cmd.AddValue("BackgroundRate", "Tasa ofrecida del tráfico UDP de fondo", backgroundRate);
    cmd.AddValue("BackgroundPacketSize", "Tamaño de paquetes UDP de fondo", backgroundPacketSize);
    cmd.AddValue("BackgroundPort", "Puerto UDP del tráfico de fondo", backgroundPort);
    cmd.AddValue("LoopTrace", "1=repetir la traza hasta Duration", loopTrace);
    cmd.AddValue("Duration", "Duración total con traza en bucle (s)", duration);
    cmd.AddValue("BackgroundFraction", "Fondo como fracción de la traza (0 = usar BackgroundRate fijo)", backgroundFraction);
    cmd.AddValue("QueuePackets", "Tamaño de la cola TBF en paquetes", queuePackets);
    cmd.AddValue("Run", "Número de repetición: cambia la semilla (1..30)", run);
    cmd.AddValue("RandomStart", "1=empezar la traza en un punto aleatorio", randomStart);
    cmd.AddValue("BgOnMean", "Duración media de las ráfagas de fondo (s)", bgOnMean);
    cmd.AddValue("BgOffMean", "Duración media de las pausas del fondo (s); 0 = constante", bgOffMean);
    cmd.Parse(argc, argv);

    // Semilla fija + número de corrida. Mismo Run = misma red; Run distinto = red independiente
    RngSeedManager::SetSeed(12345);
    RngSeedManager::SetRun(run);
    if (bgOnMean <= 0.0) NS_FATAL_ERROR("BgOnMean debe ser mayor que cero.");
    gBgPeak = (bgOffMean > 0.0) ? (bgOnMean + bgOffMean) / bgOnMean : 1.0;

    DataRate initialRate(dataRate);
    DataRate bgRate(backgroundRate);
    if (initialRate.GetBitRate() == 0) NS_FATAL_ERROR("DataRate debe ser mayor que cero.");
    if (bgRate.GetBitRate() == 0) NS_FATAL_ERROR("BackgroundRate debe ser mayor que cero.");
    if (backgroundPacketSize == 0) NS_FATAL_ERROR("BackgroundPacketSize debe ser mayor que cero.");
    if (noTraceDuration <= 0.0) NS_FATAL_ERROR("NoTraceDuration debe ser mayor que cero.");
    if (backgroundFraction < 0.0 || backgroundFraction >= 1.0)
        NS_FATAL_ERROR("BackgroundFraction debe estar entre 0 y 0.99.");
    gBgFraction = useTrace ? backgroundFraction : 0.0;

    GlobalValue::Bind("SimulatorImplementationType", StringValue("ns3::RealtimeSimulatorImpl"));
    GlobalValue::Bind("ChecksumEnabled", BooleanValue(true));

    // Solo se lee el archivo si la traza está activada.
    std::vector<TraceSample> samples;
    if (useTrace)
    {
        std::ifstream input(traceFile);
        if (!input.is_open()) NS_FATAL_ERROR("No se pudo abrir la traza: " << traceFile);

        std::string line;
        uint32_t lineNumber = 0;
        while (std::getline(input, line))
        {
            ++lineNumber;
            if (line.find_first_not_of(" \t\r") == std::string::npos) continue;

            std::istringstream row(line);
            TraceSample sample{};
            if (!(row >> sample.time >> sample.rateMbps))
                NS_FATAL_ERROR("Formato inválido en línea " << lineNumber << " de " << traceFile);
            if (sample.time < 0.0 || sample.rateMbps <= 0.0)
                NS_FATAL_ERROR("Tiempo o tasa no válidos en línea " << lineNumber);
            if (!samples.empty() && sample.time <= samples.back().time)
                NS_FATAL_ERROR("Los tiempos deben ser estrictamente crecientes. Error en línea " << lineNumber);
            samples.push_back(sample);
        }
        input.close();
        if (samples.empty()) NS_FATAL_ERROR("La traza no contiene muestras.");
    }

    // Longitud de un ciclo de traza = última muestra + último intervalo
    double cycleLen = 0.0;
    if (useTrace)
    {
        const size_t n = samples.size();
        cycleLen = (n > 1) ? samples[n - 1].time + (samples[n - 1].time - samples[n - 2].time)
                           : samples[n - 1].time + 1.0;
    }
    const double simulationEnd = useTrace ? (loopTrace ? duration : samples.back().time + 5.0)
                                          : noTraceDuration;
    gConfiguredRateMbps = static_cast<double>(initialRate.GetBitRate()) / 1000000.0;

    // Punto de la traza en el que empieza esta repetición
    double startOffset = 0.0;
    if (useTrace && randomStart)
    {
        Ptr<UniformRandomVariable> u = CreateObject<UniformRandomVariable>();
        u->SetAttribute("Min", DoubleValue(0.0));
        u->SetAttribute("Max", DoubleValue(cycleLen));
        startOffset = u->GetValue();
    }

    gCsv.open(csvFile, std::ios::out | std::ios::trunc);
    if (!gCsv.is_open())
        NS_FATAL_ERROR("No se pudo crear el CSV: " << csvFile << ". Comprueba que exista el directorio de destino.");
    gCsv << "tiempo_s,tasa_traza_mbps,tasa_fondo_mbps,throughput_recibido_mbps,bytes_intervalo\n";

    if (useTrace)
        std::cout << "\nModo: CON TRAZA HSDPA\nTraza: " << traceFile
                  << "\nMuestras: " << samples.size()
                  << "\nInicio: " << samples.front().time << " s"
                  << "\nFinal: " << samples.back().time << " s\n";
    else
        std::cout << "\nModo: SIN TRAZA HSDPA\nTasa fija del enlace: " << dataRate
                  << "\nDuración: " << noTraceDuration << " s\n";
    std::cout << "CSV: " << csvFile << "\n\n";

    // Dos routers.
    NodeContainer routers;
    routers.Create(2);
    Ptr<Node> routerLeft = routers.Get(0);
    Ptr<Node> routerRight = routers.Get(1);
    InternetStackHelper internet;
    internet.Install(routers);

    // Interfaz física hacia PC1.
    EmuFdNetDeviceHelper emuLeft;
    emuLeft.SetDeviceName(deviceLeft);
    NetDeviceContainer devLeft = emuLeft.Install(routerLeft);
    devLeft.Get(0)->SetAddress(Mac48Address("b8:27:eb:65:51:d6"));
    Ipv4AddressHelper addressLeft;
    addressLeft.SetBase(Ipv4Address("10.10.10.0"), Ipv4Mask("255.255.255.0"), Ipv4Address("0.0.0.2"));
    Ipv4InterfaceContainer interfaceLeft = addressLeft.Assign(devLeft);

    // Interfaz física hacia PC2.
    EmuFdNetDeviceHelper emuRight;
    emuRight.SetDeviceName(deviceRight);
    NetDeviceContainer devRight = emuRight.Install(routerRight);
    devRight.Get(0)->SetAddress(Mac48Address("00:e0:4c:68:00:89"));
    Ipv4AddressHelper addressRight;
    addressRight.SetBase(Ipv4Address("10.10.20.0"), Ipv4Mask("255.255.255.0"), Ipv4Address("0.0.0.2"));
    Ipv4InterfaceContainer interfaceRight = addressRight.Assign(devRight);

    // Enlace P2P principal entre routers.
    PointToPointHelper mainLink;
    mainLink.SetDeviceAttribute("DataRate", StringValue(dataRate));
    mainLink.SetChannelAttribute("Delay", StringValue(delay));
    NetDeviceContainer mainDevices = mainLink.Install(routers);
    Ipv4AddressHelper mainAddress;
    mainAddress.SetBase(Ipv4Address("10.10.30.0"), Ipv4Mask("255.255.255.252"));
    Ipv4InterfaceContainer mainInterfaces = mainAddress.Assign(mainDevices);

    // Servidor UDP virtual de fondo, conectado al router izquierdo.
    NodeContainer bgServer;
    bgServer.Create(1);
    InternetStackHelper bgInternet;
    bgInternet.Install(bgServer);

    NodeContainer leftAccessNodes;
    leftAccessNodes.Add(routerLeft);
    leftAccessNodes.Add(bgServer.Get(0));
    CsmaHelper leftAccess;
    leftAccess.SetChannelAttribute("DataRate", StringValue("1Gbps"));
    leftAccess.SetChannelAttribute("Delay", TimeValue(MicroSeconds(100)));
    NetDeviceContainer leftAccessDevices = leftAccess.Install(leftAccessNodes);
    Ipv4AddressHelper leftAccessAddress;
    leftAccessAddress.SetBase(Ipv4Address("10.10.40.0"), Ipv4Mask("255.255.255.0"));
    Ipv4InterfaceContainer leftAccessInterfaces = leftAccessAddress.Assign(leftAccessDevices);

    // Cliente UDP virtual de fondo, conectado al router derecho.
    NodeContainer bgClient;
    bgClient.Create(1);
    bgInternet.Install(bgClient);
    NodeContainer rightAccessNodes;
    rightAccessNodes.Add(routerRight);
    rightAccessNodes.Add(bgClient.Get(0));
    CsmaHelper rightAccess;
    rightAccess.SetChannelAttribute("DataRate", StringValue("1Gbps"));
    rightAccess.SetChannelAttribute("Delay", TimeValue(MicroSeconds(100)));
    NetDeviceContainer rightAccessDevices = rightAccess.Install(rightAccessNodes);
    Ipv4AddressHelper rightAccessAddress;
    rightAccessAddress.SetBase(Ipv4Address("10.10.50.0"), Ipv4Mask("255.255.255.0"));
    Ipv4InterfaceContainer rightAccessInterfaces = rightAccessAddress.Assign(rightAccessDevices);

    // Tráfico UDP de fondo que cruza el mismo enlace P2P.
    OnOffHelper bgSource("ns3::UdpSocketFactory",
                         InetSocketAddress(rightAccessInterfaces.GetAddress(1), backgroundPort));
    // Tasa inicial del fondo
    DataRate bgStart = bgRate;
    if (gBgFraction > 0.0)
        bgStart = DataRate(static_cast<uint64_t>(std::max(gConfiguredRateMbps * gBgFraction, 0.001) * 1000000.0));
    gBgRateMbps = static_cast<double>(bgStart.GetBitRate()) / 1000000.0;
    bgSource.SetAttribute("DataRate", DataRateValue(DataRate(static_cast<uint64_t>(bgStart.GetBitRate() * gBgPeak))));
    bgSource.SetAttribute("PacketSize", UintegerValue(backgroundPacketSize));
    // Ráfagas y pausas de duración aleatoria (exponencial) que dependen del Run
    if (bgOffMean > 0.0)
    {
        bgSource.SetAttribute("OnTime", StringValue("ns3::ExponentialRandomVariable[Mean=" + std::to_string(bgOnMean) + "]"));
        bgSource.SetAttribute("OffTime", StringValue("ns3::ExponentialRandomVariable[Mean=" + std::to_string(bgOffMean) + "]"));
    }
    else
    {
        bgSource.SetAttribute("OnTime", StringValue("ns3::ConstantRandomVariable[Constant=1]"));
        bgSource.SetAttribute("OffTime", StringValue("ns3::ConstantRandomVariable[Constant=0]"));
    }
    ApplicationContainer bgSourceApp = bgSource.Install(bgServer.Get(0));
    gBgApp = bgSourceApp.Get(0);

    PacketSinkHelper bgSink("ns3::UdpSocketFactory",
                            InetSocketAddress(Ipv4Address::GetAny(), backgroundPort));
    ApplicationContainer bgSinkApp = bgSink.Install(bgClient.Get(0));
    bgSinkApp.Start(Seconds(0.5));
    bgSinkApp.Stop(Seconds(simulationEnd - 0.1));
    bgSourceApp.Start(Seconds(2.0));
    bgSourceApp.Stop(Seconds(simulationEnd - 0.1));

    // Reenvío IPv4 en los routers.
    for (uint32_t r = 0; r < routers.GetN(); ++r)
    {
        Ptr<Ipv4> ipv4 = routers.Get(r)->GetObject<Ipv4>();
        for (uint32_t i = 1; i < ipv4->GetNInterfaces(); ++i)
            ipv4->SetForwarding(i, true);
    }
    Ipv4GlobalRoutingHelper::PopulateRoutingTables();

    // Colas TBF en ambos sentidos del enlace P2P.
    TrafficControlHelper tch;
    tch.SetRootQueueDisc("ns3::TbfQueueDisc",
                         "MaxSize", QueueSizeValue(QueueSize(std::to_string(queuePackets) + "p")),
                         "Burst", UintegerValue(125000),
                         "Rate", DataRateValue(initialRate),
                         "PeakRate", DataRateValue(DataRate("0bps")));
    tch.Uninstall(mainDevices);
    QueueDiscContainer mainQueues = tch.Install(mainDevices);

    Ptr<PointToPointNetDevice> leftP2p = DynamicCast<PointToPointNetDevice>(mainDevices.Get(0));
    Ptr<PointToPointNetDevice> rightP2p = DynamicCast<PointToPointNetDevice>(mainDevices.Get(1));
    if (!leftP2p || !rightP2p || mainQueues.GetN() != 2)
        NS_FATAL_ERROR("No se pudieron preparar los dispositivos o las colas del enlace principal.");

    bool traceConnected = rightP2p->TraceConnectWithoutContext("MacRx", MakeCallback(&CountReceivedPacket));
    if (!traceConnected) NS_FATAL_ERROR("No se pudo conectar el contador al evento MacRx.");

    // La traza solo modifica tasas cuando UseTrace=1.
    if (useTrace)
    {
        // Se programa la traza ciclo tras ciclo hasta el final de la emulación
        // La traza se desplaza startOffset segundos. En t=0 se aplica la muestra
        // vigente en ese punto y desde ahí sigue en orden (y en bucle).
        double rate0 = samples.front().rateMbps, time0 = samples.front().time;
        for (const auto& sample : samples)
            if (sample.time <= startOffset) { rate0 = sample.rateMbps; time0 = sample.time; }
        Simulator::Schedule(Seconds(0.0), &ApplyTraceRate, leftP2p, rightP2p,
                            mainQueues.Get(0), mainQueues.Get(1), rate0, time0);

        for (uint32_t c = 0;; ++c)
        {
            const double offset = c * cycleLen - startOffset;
            if (offset >= simulationEnd) break;
            for (const auto& sample : samples)
            {
                const double at = offset + sample.time;
                if (at <= 0.0) continue;              // ya cubierto por la muestra inicial
                if (at >= simulationEnd) break;
                Simulator::Schedule(Seconds(at), &ApplyTraceRate,
                                    leftP2p, rightP2p, mainQueues.Get(0), mainQueues.Get(1),
                                    sample.rateMbps, sample.time);
            }
            if (!loopTrace) break;
        }
    }

    std::cout << "============================================\n"
              << " NS-3: DOS ROUTERS + TRAZA OPCIONAL + UDP FONDO\n"
              << "============================================\n"
              << "ROUTER IZQUIERDO: interfaz " << deviceLeft
              << ", IP PC1 " << interfaceLeft.GetAddress(0)
              << ", red virtual " << leftAccessInterfaces.GetAddress(0) << "\n"
              << "ENLACE P2P: " << mainInterfaces.GetAddress(0) << " <-> "
              << mainInterfaces.GetAddress(1) << ", retardo " << delay
              << ", tasa inicial " << dataRate << "\n"
              << "ROUTER DERECHO: interfaz " << deviceRight
              << ", IP PC2 " << interfaceRight.GetAddress(0)
              << ", red virtual " << rightAccessInterfaces.GetAddress(0) << "\n"
              << "PC1 servidor DASH real: 10.10.10.1\n"
              << "PC2 cliente DASH real: 10.10.20.1\n"
              << "UDP de fondo: " << (gBgFraction > 0.0 ? std::to_string(gBgFraction * 100) + " % de la traza" : backgroundRate) << ", paquete "
              << backgroundPacketSize << " bytes, puerto " << backgroundPort << "\n"
              << "Modo de traza: " << (useTrace ? "ACTIVADA" : "DESACTIVADA") << "\n"
              << "CSV: " << csvFile << "\nDuración: " << simulationEnd << " s\n"
              << "============================================\n"
              << "Traza en bucle: " << (loopTrace ? "SI" : "NO") << " | cola TBF: " << queuePackets << " paquetes\n"
              << "SEMILLA: Run=" << run << " | inicio en t_traza=" << std::fixed << std::setprecision(2)
              << startOffset << " s | fondo "
              << (bgOffMean > 0.0 ? "a ráfagas (on " + std::to_string(bgOnMean) + " s / off " + std::to_string(bgOffMean) + " s)"
                                  : std::string("constante")) << "\n"
              << "Esperando tráfico DASH real y UDP de fondo...\n"
              << ">>> Carga el video y pulsa Play AHORA <<<\n" << std::endl;

    Simulator::Schedule(Seconds(1.0), &SampleThroughput);
    Simulator::Stop(Seconds(simulationEnd));
    Simulator::Run();
    Simulator::Destroy();
    gCsv.close();
    std::cout << "\nCSV guardado en: " << csvFile << std::endl;
    return 0;
}
