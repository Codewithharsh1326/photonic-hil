// ============================================================================
// Renesas ForgeFPGA (SLG47910V) Top-Level RTL for Vicharak Shrike Lite
// Features:
//   1. Unidirectional SPI Slave (no inout bidirectional pins)
//   2. 64x8-bit Inverse-Cosine Pre-Distortion LUT (cos^2 linearization)
//   3. Single-Cycle Hardware INT8 ReLU / Threshold Comparator
//   4. Deterministic 8-bit PWM Generator for HW-493 650nm Laser Diode
//   5. Explicit *_en output-enable pins per ForgeFPGA IO-pad rules
// ============================================================================

(* top *) module photonic_dpd_top (
    (* iopad_external_pin, clkbuf_inhibit *) input  clk,
    (* iopad_external_pin *)                 output clk_en,

    // SPI Slave Interface (connected to RP2040 / ESP32-S3)
    (* iopad_external_pin *) input  spi_sck,
    (* iopad_external_pin *) input  spi_cs_n,
    (* iopad_external_pin *) input  spi_mosi,
    (* iopad_external_pin *) output spi_miso,
    (* iopad_external_pin *) output spi_miso_en,

    // Deterministic Laser PWM Output (drives BC547 Base via 1k resistor)
    (* iopad_external_pin *) output laser_pwm,
    (* iopad_external_pin *) output laser_pwm_en,

    // Status LED (FPGA_IO16 on Shrike Lite)
    (* iopad_external_pin *) output led,
    (* iopad_external_pin *) output led_en
);

    // ForgeFPGA requires active-high output enables for clock & output pads
    assign clk_en       = 1'b1;
    assign spi_miso_en  = ~spi_cs_n; // Drive MISO only when selected
    assign laser_pwm_en = 1'b1;
    assign led_en       = 1'b1;

    // ------------------------------------------------------------------------
    // 1. 64x8-bit Inverse-Cosine Pre-Distortion LUT
    //    Maps 6-bit linear intensity [0..63] -> 8-bit pre-distorted drive
    // ------------------------------------------------------------------------
    reg [7:0] lut_out;
    reg [5:0] lut_addr;

    always @(*) begin
        case (lut_addr)
            6'd0:  lut_out = 8'hFF; 6'd1:  lut_out = 8'hEA; 6'd2:  lut_out = 8'hE1; 6'd3:  lut_out = 8'hDA;
            6'd4:  lut_out = 8'hD4; 6'd5:  lut_out = 8'hCF; 6'd6:  lut_out = 8'hCA; 6'd7:  lut_out = 8'hC5;
            6'd8:  lut_out = 8'hC1; 6'd9:  lut_out = 8'hBD; 6'd10: lut_out = 8'hB9; 6'd11: lut_out = 8'hB5;
            6'd12: lut_out = 8'hB1; 6'd13: lut_out = 8'hAD; 6'd14: lut_out = 8'hAA; 6'd15: lut_out = 8'hA6;
            6'd16: lut_out = 8'hA3; 6'd17: lut_out = 8'h9F; 6'd18: lut_out = 8'h9C; 6'd19: lut_out = 8'h98;
            6'd20: lut_out = 8'h95; 6'd21: lut_out = 8'h92; 6'd22: lut_out = 8'h8E; 6'd23: lut_out = 8'h8B;
            6'd24: lut_out = 8'h88; 6'd25: lut_out = 8'h85; 6'd26: lut_out = 8'h81; 6'd27: lut_out = 8'h7E;
            6'd28: lut_out = 8'h7B; 6'd29: lut_out = 8'h78; 6'd30: lut_out = 8'h74; 6'd31: lut_out = 8'h71;
            6'd32: lut_out = 8'h6E; 6'd33: lut_out = 8'h6B; 6'd34: lut_out = 8'h67; 6'd35: lut_out = 8'h64;
            6'd36: lut_out = 8'h61; 6'd37: lut_out = 8'h5E; 6'd38: lut_out = 8'h5A; 6'd39: lut_out = 8'h57;
            6'd40: lut_out = 8'h54; 6'd41: lut_out = 8'h50; 6'd42: lut_out = 8'h4D; 6'd43: lut_out = 8'h49;
            6'd44: lut_out = 8'h46; 6'd45: lut_out = 8'h42; 6'd46: lut_out = 8'h3F; 6'd47: lut_out = 8'h3B;
            6'd48: lut_out = 8'h38; 6'd49: lut_out = 8'h34; 6'd50: lut_out = 8'h30; 6'd51: lut_out = 8'h2C;
            6'd52: lut_out = 8'h28; 6'd53: lut_out = 8'h24; 6'd54: lut_out = 8'h20; 6'd55: lut_out = 8'h1C;
            6'd56: lut_out = 8'h17; 6'd57: lut_out = 8'h13; 6'd58: lut_out = 8'h0E; 6'd59: lut_out = 8'h09;
            6'd60: lut_out = 8'h05; 6'd61: lut_out = 8'h02; 6'd62: lut_out = 8'h01; 6'd63: lut_out = 8'h00;
        endcase
    end

    // ------------------------------------------------------------------------
    // 2. Synchronized SPI Slave (Mode 0: CPOL=0, CPHA=0)
    //    Command byte format:
    //      Bit 7 = 0 -> LUT Pre-Distortion + Laser PWM update (Bits [5:0] = addr)
    //      Bit 7 = 1 -> Signed INT8 ReLU / Threshold check (Bits [6:0] = value)
    // ------------------------------------------------------------------------
    reg [2:0] sck_sync;
    reg [2:0] cs_sync;
    reg [1:0] mosi_sync;

    always @(posedge clk) begin
        sck_sync  <= {sck_sync[1:0],  spi_sck};
        cs_sync   <= {cs_sync[1:0],   spi_cs_n};
        mosi_sync <= {mosi_sync[0],   spi_mosi};
    end

    wire sck_rise = (sck_sync[2:1] == 2'b01);
    wire sck_fall = (sck_sync[2:1] == 2'b10);
    wire cs_active = ~cs_sync[1];

    reg [7:0] rx_shift;
    reg [7:0] tx_shift;
    reg [2:0] bit_cnt;
    reg [7:0] pwm_duty;

    assign spi_miso = tx_shift[7];

    always @(posedge clk) begin
        if (!cs_active) begin
            bit_cnt <= 3'd0;
        end else begin
            if (sck_rise) begin
                rx_shift <= {rx_shift[6:0], mosi_sync[1]};
                bit_cnt  <= bit_cnt + 3'd1;
                if (bit_cnt == 3'd7) begin
                    // Complete byte received: {rx_shift[6:0], mosi_sync[1]}
                    if (rx_shift[6] == 1'b0) begin
                        // Mode 0: Pre-distortion LUT lookup & update Laser PWM
                        lut_addr <= {rx_shift[4:0], mosi_sync[1]};
                        pwm_duty <= lut_out;
                        tx_shift <= lut_out;
                    end else begin
                        // Mode 1: Single-cycle hardware ReLU (MSB sign bit check)
                        tx_shift <= rx_shift[5] ? 8'd0 : {2'b00, rx_shift[4:0], mosi_sync[1]};
                    end
                end
            end else if (sck_fall) begin
                tx_shift <= {tx_shift[6:0], 1'b0};
            end
        end
    end

    // ------------------------------------------------------------------------
    // 3. Deterministic 12-bit Prescaled 8-bit PWM Generator (~12.2 kHz @ 50 MHz)
    //    Slowed from 195 kHz so BC547 + LM358 + RC filter switch cleanly
    // ------------------------------------------------------------------------
    reg [11:0] pwm_cnt;
    always @(posedge clk) begin
        pwm_cnt <= pwm_cnt + 12'd1;
    end
    assign laser_pwm = (pwm_cnt[11:4] < pwm_duty);

    // ------------------------------------------------------------------------
    // 4. Heartbeat LED
    // ------------------------------------------------------------------------
    reg [24:0] hb_cnt;
    always @(posedge clk) begin
        hb_cnt <= hb_cnt + 25'd1;
    end
    assign led = hb_cnt[24];

endmodule
