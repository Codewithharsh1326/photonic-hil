`timescale 1ns/1ps

module tb_photonic_dpd;
    reg clk = 0;
    reg spi_sck = 0;
    reg spi_cs_n = 1;
    reg spi_mosi = 0;

    wire clk_en, spi_miso, spi_miso_en, laser_pwm, laser_pwm_en, led, led_en;

    photonic_dpd_top dut (
        .clk(clk), .clk_en(clk_en),
        .spi_sck(spi_sck), .spi_cs_n(spi_cs_n),
        .spi_mosi(spi_mosi), .spi_miso(spi_miso), .spi_miso_en(spi_miso_en),
        .laser_pwm(laser_pwm), .laser_pwm_en(laser_pwm_en),
        .led(led), .led_en(led_en)
    );

    always #10 clk = ~clk; // 50 MHz

    task spi_send_byte(input [7:0] data);
        integer i;
        begin
            spi_cs_n = 0;
            #40;
            for (i = 7; i >= 0; i = i - 1) begin
                spi_mosi = data[i];
                #40 spi_sck = 1;
                #40 spi_sck = 0;
            end
            #40;
            spi_cs_n = 1;
            #80;
        end
    endtask

    initial begin
        $dumpfile("tb_photonic_dpd.vcd");
        $dumpvars(0, tb_photonic_dpd);
        #100;
        spi_send_byte(8'h08); // LUT addr 8
        spi_send_byte(8'h20); // LUT addr 32 (mid-scale)
        spi_send_byte(8'h3F); // LUT addr 63
        #5000;
        $display("Simulation complete. Inspect tb_photonic_dpd.vcd in GTKWave.");
        $finish;
    end
endmodule
