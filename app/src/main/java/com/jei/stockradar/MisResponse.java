package com.jei.stockradar;

import org.json.JSONArray;
import org.json.JSONObject;

/** HTTP success alone does not certify an MIS application response. */
final class MisResponse {
    private MisResponse() {}

    static JSONArray rows(JSONObject response) {
        if (response == null || !"0000".equals(response.opt("rtcode"))) {
            throw new IllegalArgumentException("MIS response status is not successful");
        }
        JSONArray rows = response.optJSONArray("msgArray");
        if (rows == null) throw new IllegalArgumentException("MIS quote array is missing");
        // A successful empty array is valid; existing callers handle no trades.
        return rows;
    }
}
