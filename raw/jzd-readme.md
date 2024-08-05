---
author: Chris Brendel
date: 2024-08-03
---
# Diidxazá/Juchitán Zapotec Dictionary (JZD) technical notes

## Key points

### Primary keys

Where possible, the JZD schema uses natural primary keys, avoiding synthetic primary keys/rowids (e.g., a primary key of `entry.entry_id` may be `geta`, not `3141`.) This facilitates researcher querying of the dataset.

### textentity and textvalue

The database stores most textual datapoints (field values, translations/transcriptions of the same datapoint, etc.) in rows of the table `textvalue`

This structure was chosen because:

* the JZD contains a rich set of data, and each field can contain values and many potential translations (i.e., two transcription systems for Diidxazá [PDLMA and *alfabeto popular*], English, and Spanish, all of which may or may not be present for a given sense). This strategy avoids specifying all fields as columns in a monolithic table of mostly null cells.
* the JZD is very granular regarding the citation for speaker/contributor--most chunks of text bear some citation information, even individual definitions or cross-references! So, this scheme allows every `textvalue` is able to be associated with multiple contributors (via the `textvalue_contributor` associative table)

The setup here is essentially an i18n-style localization scheme. The integrity of each discrete datapoint is maintained by a linker table `textentity` (which need not be used for most non-destructive queries).

### Parameters and values

Some singular parameters are stored as columns of `entry` or `sense` (e.g., `entry.pos_id`, which is both a string value and a foreign key to `pos.pos_id`).

Most parameters, though, could have several values per sense (e.g., a sense might have several variant forms). These values could be serialized (as they are in CLDF), but for data integrity, the JZD underlingly stores them normalized via an associative table:

* Table `field` specifies the possible fields
* Table `sense_field` contains associations linking these `field`s to the `sense`s that have a value for them.
* `sense_field.text_id` contains the reference to this value, whereas the rows of `textvalue` contain the actual value across various languages/transcription systems.

### Incomplete/not-implemented components

Gabriela and I are still in the process of standardizing/normalizing the content of the JZD from its erstwhile Toolbox data. So, many of the actual values of the various fields in this database may have been mis-parsed or contain incomplete data. 

Although this fact mostly affects the content, there are also a few particular structural implications:

* **Crossreferences** will eventually be implemented in this database (at the field level, e.g. for synonyms, and at the entry level for generic crossreferences). Since the underlying data is not entirely consistent yet, we have chosen to exclude all cross-references from the 10% sample until we can ensure full referential integrity.
* **Examples** have not yet been de-duplicated, have not been given their final public-facing free translations in English and Spanish, and do not yet feature *alfabeto popular* transliterations. In particular, we are aware that the English & Spanish glosses for these examples often contain notes for the lexicographer (e.g. `CK`) and nonstandard representations of non-ASCII characters (e.g. Spanish `ñ` is represented `n*`, and 'á' as `a*`); the free translations for final publication will not feature these notes or encoding idiosyncrasies.
* The schema allows for **parts-of-speech to be specified as subcategories** of other POS (potentially useful for searching/sorting), but this has not been completed yet.
* Similarly, **fields** can be **arranged into categories** (`field_category`) and given a specified **order** for presentation purposes, but currently are not.
* As the 10% sample has been produced before we have fully migrated into our own RDBMS, there is bound to be unintentionally-included artefacts in some fields that result from inconsistent coding in the original Toolbox data. Substantial efforts have already been undertaken to automatically exclude the extraneous data which is consistently-identifiable, but the issues that remain will be semi-manually resolved by GPB and CDB once we have fully transitioned to our RDBMS backend.

## Example queries/views

Here are some examples of how the data can be subsetted or de-normalized (approaching something more directly usable by entities that consume CLDF). I haven't yet stored these as views on the database, but could.

### Get English definitions, using preferred alfabeto popular headwords

```sql
SELECT trans_lex.content AS Headword,
    entry.pos_id AS Pos,
    sense.sense_id, 
    textvalue.content AS Definition
FROM entry
JOIN textvalue trans_lex ON trans_lex.text_id = entry.headword_text_id
JOIN sense USING (entry_id)
JOIN sense_field ON sense_field.sense_id = sense.sense_id
JOIN field USING (field_id)
JOIN textvalue ON sense_field.text_id = textvalue.text_id
WHERE trans_lex.language_id = 'jz_ap'
    AND sense_field.field_id = 'PUB_DEF' 
    AND textvalue.language_id = 'en'
ORDER BY trans_lex.language_id ASC, field.field_id DESC
```

### Get examples in various languages/transcriptions

```sql
SELECT entry_id, tv.text_id, GROUP_CONCAT(tc.contributor_id),
    MAX(CASE WHEN tv.language_id = 'jz_pdlma' THEN tv.content END) AS 'PDLMA',
    MAX(CASE WHEN tv.language_id = 'jz_ap' THEN tv.content END) AS 'AP',
    MAX(CASE WHEN tv.language_id = 'en' THEN tv.content END) AS 'EN',
    MAX(CASE WHEN tv.language_id = 'sp' THEN tv.content END) AS 'SP'
FROM sense_example
JOIN sense USING (sense_id)
LEFT JOIN example USING (example_id)
LEFT JOIN textvalue tv ON tv.text_id = example.text_id
LEFT JOIN textvalue_contributor tc ON tc.text_value_id = tv.text_value_id
GROUP BY entry_id, example_id, tv.text_id, tc.contributor_id
```
