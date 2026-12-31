// Read-only host counters. Device utilization is the whole GPU, not per process.
#import <Foundation/Foundation.h>
#import <IOKit/IOKitLib.h>
#include <libproc.h>
#include <sys/sysctl.h>
#include <sys/resource.h>
#include <mach/mach_time.h>
#include <sys/time.h>
#include <stdint.h>
#include <unistd.h>
struct host_sample {
    double ts,mono,continuous,swap_mib,pressure,thermal,gpu,util_renderer,gpu_use,gpu_alloc;
    double phys,rss,read,write,pgins,user_s,sys_s,footprint_peak;
};
int read_host(int pid, struct host_sample *s) {
    @autoreleasepool {
        static mach_timebase_info_data_t t;
        if (!t.denom) mach_timebase_info(&t);
        const double k=(double)t.numer/t.denom/1e9;
        s->ts=NSDate.date.timeIntervalSince1970;
        s->mono=mach_absolute_time()*k; s->continuous=mach_continuous_time()*k;
        int level=0;size_t n=sizeof(level);
        sysctlbyname("kern.memorystatus_vm_pressure_level",&level,&n,NULL,0);s->pressure=level;
        struct xsw_usage swap={0};n=sizeof(swap);sysctlbyname("vm.swapusage",&swap,&n,NULL,0);
        s->swap_mib=(double)swap.xsu_used/1048576.;
        s->thermal=NSProcessInfo.processInfo.thermalState;
        static io_service_t service;
        if(!service)service=IOServiceGetMatchingService(kIOMainPortDefault,IOServiceMatching("AGXAccelerator"));
        s->gpu=-1;
        if(service) {
            NSDictionary *v=CFBridgingRelease(IORegistryEntryCreateCFProperty(service,CFSTR("PerformanceStatistics"),kCFAllocatorDefault,0));
            if(v[@"Device Utilization %"])s->gpu=[v[@"Device Utilization %"] doubleValue];
            s->util_renderer=[v[@"Renderer Utilization %"] doubleValue];
            s->gpu_use=[v[@"In use system memory"] doubleValue];s->gpu_alloc=[v[@"Alloc system memory"] doubleValue];
        }
        struct rusage_info_v4 r={0};
        int rc=proc_pid_rusage(pid,RUSAGE_INFO_V4,(rusage_info_t *)&r);
        if (rc==0) {
            s->phys=r.ri_phys_footprint;s->rss=r.ri_resident_size;
            s->read=r.ri_diskio_bytesread;s->write=r.ri_diskio_byteswritten;s->pgins=r.ri_pageins;
            s->user_s=r.ri_user_time*k;s->sys_s=r.ri_system_time*k;s->footprint_peak=r.ri_lifetime_max_phys_footprint;
        }
        return rc;
    }
}
