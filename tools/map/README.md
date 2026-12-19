# The map file

`build.py` makes the one file that Orbit's map needs: the outlines of countries, and the names and positions of 31,000 towns. `install.sh` downloads the finished file, so only maintainers need this.

Put these files in a folder. `build.py` knows their addresses and checksums.

| File | From | Licence |
|---|---|---|
| `ne_50m_admin_0_countries.zip`, `ne_50m_admin_0_breakaway_disputed_areas.zip` (both version 5.1.1), `ne_50m_admin_0_boundary_lines_land.zip` (5.1.0), `ne_50m_lakes.zip` (5.0.0) | [Natural Earth](https://www.naturalearthdata.com), as of 2022 | [Public domain](https://www.naturalearthdata.com/about/terms-of-use/) |
| `cities15000.zip`, `admin1CodesASCII.txt` | [GeoNames](https://www.geonames.org), as of 2026-12-19 | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), credit required |

```sh
python3 -m tools.map.build <folder> orbitpat-map-1.txt
```

It needs nothing but Python, and takes about 20 seconds. The same files always give the same bytes.

GeoNames replaces its files every day, so its address has newer ones by now. The ones used here are kept with the release `map-data-1`. For newer data, change the checksums and the date in `build.py`, and publish the result as `map-data-2`.

## What it decides

- **Disputed areas** are those in Natural Earth's own file. Each one is named in `build.py`, as a choice, and an area that is not there stops it. The maintainer left two out, which stay a part of their country: eastern Sabah in Malaysia and Junagadh in India. The others are cut out of every country, and a town in one has no country here. The file also says where a line is the edge of such an area, so that it can be drawn dashed.
- **Disputed borders** are those that Natural Earth does not call international, and the one between Kosovo and Serbia. They are dashed too.
- **No contradictions:** the words must not name another country than the map shows. The map is rough, so about a hundred towns at a border lie on its wrong side by a few kilometres. At a disputed border such a town has no country here. East Jerusalem has none either, like Jerusalem. Elsewhere it keeps its own. A town that is more than 11 km inside another country is left out: Ceuta, Melilla and Kafia Kingi.
- **Doubtful names:** [doubtful.txt](doubtful.txt) lists towns whose names are also words or first names. "Where is Jupiter?" is not about Florida. Towns that share their name with a region elsewhere, or with a town in another spelling that is three times as large, are marked too. Capitals and towns above 250,000 people are not.
- **Short names:** a town above 50,000 people is also found by the short form that people use, such as Newcastle for Newcastle upon Tyne, Halle for Halle (Saale) and Cebu for Cebu City. But it must not push out a larger town that is really called that.
- **English names** that GeoNames only has among hundreds of spellings, such as Cologne, are in `build.py`.
- **Faulty entries:** notes of editors, addresses, numbers of quarters, wrong articles and capitals that cannot be found stop the build, because a published file never changes again. `REPAIRED` has the names that were mended by hand.
