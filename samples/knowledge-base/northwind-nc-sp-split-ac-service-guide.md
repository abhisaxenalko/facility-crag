# Northwind Climate NC-SP Series Ductless Split Air Conditioner: Field Service Guide

Document ID: NWC-SG-SP-04, Revision C. Applies to models NC-SP09, NC-SP12, NC-SP18 and NC-SP24 (9,000 to 24,000 BTU/h, R-32 refrigerant).
Asset type: HVAC split system (wall-mounted indoor unit, outdoor condensing unit).

> This is a fictional sample manual created for testing FacilityAssist. Northwind Climate is not a real manufacturer.

## 1. Safety before any work

1. Isolate the outdoor unit at its local isolator **and** the indoor unit at the distribution board. Apply your site lockout/tagout (LOTO) lock and tag to both points.
2. Wait **5 minutes** after isolation before opening the outdoor unit. The inverter board's DC bus capacitors hold a dangerous charge. Confirm less than 10 V DC across the capacitor terminals (P and N) with a meter rated CAT III or better.
3. R-32 is mildly flammable (A2L). No naked flames, no smoking, and ventilate the area before opening any refrigerant circuit.
4. Refrigerant recovery, brazing, leak repair and recharging must only be done by an **F-gas certified technician**. A general technician may check pressures with gauges but must not open the circuit.
5. Use a ladder or platform rated for the work height. Wall units above 2 m need a second person.

## 2. Normal operating values

| Measurement | Normal range (cooling mode, 35 °C outdoor) |
|---|---|
| Suction pressure (R-32) | 8.5 to 10.5 bar gauge |
| Discharge pressure (R-32) | 26 to 30 bar gauge |
| Supply air temperature at indoor unit | 10 to 14 °C |
| Temperature drop across indoor coil | 10 to 14 K |
| Compressor current, NC-SP12 | 4.5 to 6.0 A |
| Compressor current, NC-SP24 | 8.5 to 11.0 A |
| Condensate drain fall | at least 1 in 100 |

## 3. Fault codes (shown on the indoor unit display)

| Code | Meaning | Most likely causes |
|---|---|---|
| E1 | Indoor room temperature sensor fault | Sensor unplugged, sensor resistance out of range |
| E2 | Indoor coil temperature sensor fault | Sensor unplugged or damaged |
| E4 | Indoor fan motor fault (speed feedback lost) | Seized fan, failed motor, loose connector CN7 |
| E6 | Communication error between indoor and outdoor units | Loose or wrong interconnect wiring, outdoor unit has no power |
| E9 | Condensate pump / high water level | Blocked drain, failed condensate pump, float switch stuck |
| F3 | Outdoor discharge temperature too high | Low refrigerant charge, blocked condenser coil |
| F5 | High pressure protection | Blocked condenser, outdoor fan failed, overcharge |
| P1 | Supply voltage too high or too low | Supply outside 198 to 253 V AC |
| P4 | Inverter compressor drive fault | Compressor wiring fault, failed inverter board |
| H6 | Outdoor fan motor fault | Seized outdoor fan, failed motor |

## 4. Troubleshooting: unit runs but is not cooling

Work through these checks in order. Stop at the first one that finds the fault.

1. **Check the mode and set point.** Confirm the remote is in COOL (snowflake), not FAN or DRY, and the set point is at least 2 °C below room temperature.
2. **Check the air filters.** Open the front panel and remove both filters. If more than half the mesh is blocked, wash them in lukewarm water, dry fully and refit. Blocked filters are the most common cause of poor cooling.
3. **Check the outdoor unit is running.** The outdoor fan and compressor should start within 3 minutes of a cooling call. If the outdoor unit is silent, check for an E6 or P1 code and check the outdoor isolator.
4. **Check the condenser coil.** Look for leaves, dust or plastic sheeting blocking the outdoor coil. Keep at least 300 mm clearance at the back and 500 mm at the front. Clean the coil with a soft brush or low-pressure water from the inside out.
5. **Measure the temperature drop.** Measure return air and supply air at the indoor unit after 15 minutes of running. A drop below 8 K points to a refrigerant problem.
6. **Check pressures (gauges only).** Connect gauges to the service port. Suction below 7 bar with a frosted or iced indoor coil points to a low refrigerant charge or a leak.
7. **If the charge is low:** do **not** top up. A low charge means a leak. Hand over to an F-gas certified technician for leak detection and repair. Record the pressures you measured.

**Verify the fix:** after 20 minutes in COOL with the set point at 18 °C, the supply air should be 10 to 14 °C and the room temperature should be falling.

**Escalate if:** the suction pressure is low, the indoor coil is iced, the compressor current is outside the table in section 2, or the unit trips again within 24 hours.

## 5. Troubleshooting: E4 indoor fan motor fault

1. Isolate and lock out the indoor unit (section 1).
2. Remove the front panel and the display cover.
3. Turn the indoor fan (the long barrel fan) by hand. It should spin freely and coast for about one turn. If it is stiff or rubs, check for debris and for a cracked fan blade.
4. Check connector **CN7** on the indoor control board is fully seated. Unplug and replug it once.
5. Measure the motor winding resistance between the red and black wires at CN7: **60 to 90 ohm** is normal. Open circuit means the motor has failed.
6. Restore power and run in FAN mode at high speed for 5 minutes.

**Verify the fix:** the fan reaches full speed within 10 seconds and E4 does not return.

**Escalate if:** the winding resistance is out of range (replace motor, part NWC-FM-SP-01) or E4 returns with a free-spinning fan (likely control board, part NWC-PCB-IDU-12).

## 6. Troubleshooting: E9 water leaking from the indoor unit

1. Isolate and lock out the indoor unit.
2. Check the drain pan under the coil for standing water and slime.
3. Clear the drain line by flushing with clean water. Use a wet-dry vacuum at the outside end if needed. Do not use compressed air above 2 bar; it can split the joints.
4. Check the drain has a continuous fall of at least 1 in 100 with no dips or kinks.
5. If a condensate pump is fitted, pour 200 ml of water into the pan and confirm the pump starts within 30 seconds and the float switch drops back.
6. Add one drain tablet (algae inhibitor) to the drain pan.

**Verify the fix:** run COOL for 30 minutes. The pan stays below half full and no water drips from the unit.

**Escalate if:** the drain pan is cracked (replace, part NWC-DP-SP-02) or the pump does not start with power present.

## 7. Troubleshooting: F5 high pressure protection

1. Check the outdoor fan runs when the compressor runs. If not, see code H6.
2. Clean the condenser coil (section 4, step 4). In summer, a blocked condenser causes most F5 trips.
3. Check nothing is blowing hot air back into the outdoor unit, such as another unit discharging into it.
4. Reset by isolating power for 3 minutes, then restart.

**Escalate if:** F5 returns with a clean coil and a running fan. The charge may be too high, which needs an F-gas certified technician.

## 8. Planned preventive maintenance (every 3 months)

1. Clean or wash the indoor air filters.
2. Inspect and clean the condenser coil.
3. Flush the condensate drain and add a drain tablet.
4. Check the interconnect cable and outdoor terminals for heat damage.
5. Record supply air temperature and compressor current against the table in section 2.

Annually: clean the indoor coil and barrel fan with a coil cleaning bag and approved non-acid cleaner.

## 9. Spare parts

| Part | Part number |
|---|---|
| Indoor fan motor | NWC-FM-SP-01 |
| Indoor control board (NC-SP09/12) | NWC-PCB-IDU-12 |
| Indoor control board (NC-SP18/24) | NWC-PCB-IDU-24 |
| Drain pan | NWC-DP-SP-02 |
| Room temperature sensor (10 kΩ at 25 °C) | NWC-TS-10K |
| Outdoor fan motor | NWC-FM-ODU-03 |
