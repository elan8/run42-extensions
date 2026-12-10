//! STM32F407 firmware that mirrors input PA0 to output PD12.
#![no_std]
#![no_main]

use core::ptr::{read_volatile, write_volatile};

const RCC_AHB1ENR: *mut u32 = 0x4002_3830 as *mut u32;
const GPIOA_IDR: *const u32 = 0x4002_0010 as *const u32;
const GPIOD_MODER: *mut u32 = 0x4002_0c00 as *mut u32;
const GPIOD_BSRR: *mut u32 = 0x4002_0c18 as *mut u32;

#[cfg(labwired_adc)]
#[no_mangle]
static mut ADC_CODE: u32 = 0;

#[cfg(labwired_adc)]
fn sample_adc() {
    let adc = 0x4001_2000_usize;
    unsafe {
        write_volatile((adc + 0x34) as *mut u32, 1); // PA1, ADC1 channel 1.
        write_volatile((adc + 8) as *mut u32, 1 | (1 << 30));
        while read_volatile(adc as *const u32) & 2 == 0 {}
        write_volatile(
            &raw mut ADC_CODE,
            read_volatile((adc + 0x4c) as *const u32) & 0x0fff,
        );
    }
}

#[no_mangle]
extern "C" fn Reset() -> ! {
    unsafe {
        write_volatile(RCC_AHB1ENR, read_volatile(RCC_AHB1ENR) | 0b1001);
        write_volatile(GPIOD_MODER, 1 << 24);
        #[cfg(labwired_adc)]
        {
            let apb2_enr = 0x4002_3844 as *mut u32;
            write_volatile(apb2_enr, read_volatile(apb2_enr) | (1 << 8));
            write_volatile(0x4001_2008 as *mut u32, 1);
        }
        loop {
            let pressed = read_volatile(GPIOA_IDR) & 1 != 0;
            write_volatile(GPIOD_BSRR, 1 << if pressed { 12 } else { 28 });
            #[cfg(labwired_adc)]
            sample_adc();
        }
    }
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    loop {}
}
