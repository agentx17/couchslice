// Test fixture: short excerpts of src/slic3r/GUI/Tab.cpp from bambulab/BambuStudio
// tag v02.09.02.65. Copyright its authors, licensed under the AGPL-3.0.
void TabPrint::build()
{
    if (m_presets == nullptr)
        m_presets = &m_preset_bundle->prints;
    load_initial_data();


    page = add_options_page(L("Strength"), "empty");
        optgroup = page->new_optgroup(L("Walls"), L"param_wall");
        append_multi_nozzle_auto_line(optgroup, "wall_loops", "wall-generator");
        optgroup->append_single_option_line("alternate_extra_wall");
        optgroup->append_single_option_line("embedding_wall_into_infill");

        optgroup->append_single_option_line("detect_thin_wall","wall-generator");

        optgroup = page->new_optgroup(L("Sparse infill"), L"param_infill");
        optgroup->append_single_option_line("sparse_infill_density");

// Reload current config (aka presets->edited_preset->config) into the UI fields.

void TabFilament::build_filament_page(const PageShp& page)
{

        optgroup = page->new_optgroup(L("Print temperature"), L"param_temperature");

        line = { L("Nozzle"), L("Nozzle temperature when printing") };
        line.append_option(optgroup->get_option("nozzle_temperature_initial_layer", 0));
        line.append_option(optgroup->get_option("nozzle_temperature", 0));
        optgroup->append_line(line);


void TabFilament::build()

    build_filament_page(add_options_page(L("Filament"), "spool"));

void TabPrinter::build_unregular_pages(bool from_initial_build/* = false*/)

        const wxString& page_name = (m_extruders_count > 1) ? wxString::Format("Extruder %d", int(extruder_idx + 1)) : wxString::Format("Extruder");

        auto page = add_options_page(page_name, "empty", true);

            optgroup = page->new_optgroup(L("Retraction"), L"param_retraction");
            append_multi_nozzle_auto_line(optgroup, "retraction_length", "parameter/retraction#length", extruder_idx);
            optgroup->append_single_option_line("z_hop", "parameter/retraction#z-hop-when-retracting", extruder_idx);

PageShp TabPrinter::build_kinematics_page()
{
    auto page = add_options_page(L("Motion ability"), "cog", true);

    const std::vector<std::string> speed_axes{
        "machine_max_speed_x",
        "machine_max_speed_y",
        "machine_max_speed_z",
        "machine_max_speed_e"
    };
    auto optgroup = page->new_optgroup(L("Speed limitation"), "param_speed");
        for (const std::string &speed_axis : speed_axes)	{
            append_option_line(optgroup, speed_axis);
        }

    const std::vector<std::string> axes{ "x", "y", "z", "e" };
    optgroup = page->new_optgroup(L("Acceleration limitation"), "param_acceleration");
        for (const std::string &axis : axes)	{
            append_option_line(optgroup, "machine_max_acceleration_" + axis);
        }
        append_option_line(optgroup, "machine_max_acceleration_extruding");
        append_option_line(optgroup, "machine_max_acceleration_retracting");
