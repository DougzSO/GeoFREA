# M1: hydrographic layers and independent sources (provenance, licence, SHA-256)

Checked 2026-12-09. Data stay under `GEOFREA_DATA_DIR/raw/hydrosheds/_global/`; nothing here is redistributed with the repository. Licence is stated per layer; none is assumed from another layer.

| Layer | Version, institution | Coverage and use | Licence (as verified) | Independence from GEM / HydroRIVERS |
|---|---|---|---|---|
| HydroRIVERS | v1.0, HydroSHEDS (WWF, Lehner and Grill 2013) | reach network, `HYRIV_ID`, `MAIN_RIV`; association of plants to the network | HydroSHEDS licence agreement (see below) | the reference network; not independent of the basin layer |
| HydroBASINS standard | v1c, HydroSHEDS; levels 1 to 12; zips `hybas_sa/as/eu_lev01-12_v1c.zip`, level 12 read in place | basin of a plant, basin-consistency check, basin-level interval of approximate plants | "freely available for scientific, educational and commercial use", under the same agreement as the HydroSHEDS core products; the text of that agreement (redistribution, attribution) is in the HydroSHEDS Technical Documentation and was NOT captured here. The page stored as `license_page_2026-12-09.html` is the product index, not the agreement. Redistribution is therefore not assumed: internal use only | derived from the same elevation data as HydroRIVERS, so basin consistency is not an independent check of the network |
| GDW barriers | v1 delta, Global Dam Watch (JRC); shapefile and TechDoc | dam points placed on the river network with their own `HYRIV_ID` and `HYBAS_L12`; verification set | CC BY 4.0 (`copyright.txt`, European Union 1995-2026): credit and indicate changes | independent of GEM as a record of dams (own compilation); shares HydroRIVERS and HydroBASINS as reference layers |
| ANA BHO / SNIRH (Brazil) | not acquired | national hydrography | licence not found in the metadata records; unverified | would be independent of HydroRIVERS (IBGE 1:250,000 plus SRTM); internal inspection only until the licence is confirmed |
| APA / SNIRH (Portugal) | not acquired | national basins; "Rede hidrográfica GeoCodificada" on dados.gov.pt | CC BY 4.0 on the dataset page, documentation missing, edition 2015, producer not confirmed | reviewed 2026-12-09: not adequate to validate plant-river association (no documented positional accuracy, producer unconfirmed); not incorporated; OQ-129 closed with scope limitation |
| India-WRIS (CWC) | not acquired | national basins, rivers | no licence for the river layer; station and groundwater data are free to download | reviewed 2026-12-09: no licence for redistribution; not incorporated; OQ-129 closed with scope limitation |

Citation of HydroSHEDS products: Lehner, B., Grill, G. (2013). Global river hydrography and network routing: baseline data and new approaches to study the world's large river systems. Hydrological Processes, 27(15): 2171-2186. https://doi.org/10.1002/hyp.9740

## Files and SHA-256

| File | Bytes | SHA-256 |
|---|---|---|
| HydroBASINS_v1_standard/hybas_as_lev01-12_v1c.zip | 376386706 | 5f2a9c384829b59a22b2857c79bc294602aaa29c8794abd1e7bd7cf01057cc4a |
| HydroBASINS_v1_standard/hybas_eu_lev01-12_v1c.zip | 360873795 | 26e11e89c5b2dc5088bffff0bfaa5d8ff51e94143b1b576c9eba8b5ccbff7be8 |
| HydroBASINS_v1_standard/hybas_sa_lev01-12_v1c.zip | 334160720 | fb012e48419bda0a7f4d0ebc56efcd906ad0e3bde324b9c70fac9693e2d21a72 |
| HydroBASINS_v1_standard/hydrobasins_product_page_2026-12-09.html | 47551 | 2f445a22939d08afb849d8e74d7a3a820ba39fd5e396045f44e2c8ebbfb50fd2 |
| HydroBASINS_v1_standard/license_page_2026-12-09.html | 47988 | fa1f22fdb80e67b6d5d3f49ab9e1ed2399ffb641e66e2ab8c617d26e8c1f4c17 |
| GDW_v1_delta/GDW_barriers_v1_delta.shp | 1152160 | a2d220560372784bf883025842719705f169894be9be263c83bc9b6aa5294b7d |
| GDW_v1_delta/GDW_barriers_v1_delta.dbf | 69948774 | 937341c0524321e27db50f5e8f4732f27770dc52618395da0d4155ce5c184e58 |
| GDW_v1_delta/GDW_barriers_v1_delta.shx | 329260 | 4a22b6d555bee804d8ad4ab169e87f587363d0183a802fcb6b50d773bffbb785 |
| GDW_v1_delta/GDW_barriers_v1_delta.prj | 145 | a02a27b1d1982c8516d83398e85a3c8b1aef1713c13ef4d84d7bde17430c07c4 |
| GDW_v1_delta/GDW_TechDoc_v1_delta.pdf | 708513 | 25fc857fd88dc60b2b91008684f3803f266b220c363bbe7aeabbf65c6b9b9a4c |
| GDW_v1_delta/copyright.txt | 540 | f20723519a580fb35b3499870f0b1baea54f483195105416e547f0014f1610d2 |

## What this means for the association

Only Brazil has a verification set large enough (at least 20 verified pairs per half) for a per-country limit. Portugal and India stay exploratory. The three layers in hand share the HydroSHEDS reference network, so no layer in hand verifies the network itself; an independent national network (BHO for Brazil) would, once its licence is confirmed.
