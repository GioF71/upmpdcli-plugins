/* Copyright (C) 2016-2026 J.F.Dockes
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are
 * met:
 * 
 *     (1) Redistributions of source code must retain the above copyright
 *     notice, this list of conditions and the following disclaimer. 
 * 
 *     (2) Redistributions in binary form must reproduce the above copyright
 *     notice, this list of conditions and the following disclaimer in
 *     the documentation and/or other materials provided with the
 *     distribution.  
 *     
 *     (3)The name of the author may not be used to
 *     endorse or promote products derived from this software without
 *     specific prior written permission.
 * 
 * THIS SOFTWARE IS PROVIDED BY THE AUTHOR ``AS IS'' AND ANY EXPRESS OR
 * IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
 * WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
 * DISCLAIMED. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY DIRECT,
 * INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
 * (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
 * SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION)
 * HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT,
 * STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING
 * IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 * POSSIBILITY OF SUCH DAMAGE.  
 **********************************************************/

#ifndef PICOXML_H_INCLUDED
#define PICOXML_H_INCLUDED

/** 
 * PicoXMLParser: a single include file parser for an XML-like, but restricted language, adequate
 * for config files, not for arbitrary externally generated data.
 * 
 *  - The code depends on nothing but the C++ standard library
 *  - The input to the parser is a single C++ string. We do not deal with
 *    input in several pieces or files.
 *  - SAX mode only. You have access to the current tag stack. 
 *  - Checks for proper tag nesting and not much else.
 *  - MISSING support: 
 *    - No CDATA support
 *    - No DOCTYPE support
 *    - No processing of namespaces.
 *  - Not fast: a lot of std::string and memory allocations.
 *
 * A typical input would be like the following (you can add XML declarations, whitespace and 
 * newlines to taste).
 *
 * <top>top chrs1<sub attr="attrval">sub chrs</sub>top chrs2 <emptyelt /></top>
 *
 * Usage: subclass PicoXMLParser, overriding the methods in the "protected:" section (look there 
 * for more details), call the constructor with your input, then call parse().
 */
#include <limits.h>

#include <string>
#include <vector>
#include <map>
#include <sstream>
#include <iostream>

// For client code compatibility when used in place of Expat
typedef char XML_Char;

class PicoXMLParser {
public:
    /**
     * @param input is used by reference and must remain valid until our deletion.
     */
    PicoXMLParser(const std::string& input)
        : m_input(input), m_pos(0) {}
    /** Reject temporaries: the input is kept by reference (see above). */
    PicoXMLParser(std::string&&) = delete;
    
    virtual ~PicoXMLParser() = default;
    PicoXMLParser(const PicoXMLParser&) = delete;
    PicoXMLParser& operator=(const PicoXMLParser&) = delete;

    virtual bool parse() {
        return _parse();
    }
    virtual bool Parse() {
        return _parse();
    }

    virtual std::string getLastErrorMessage() {
        return m_reason.str();
    }
    virtual std::string::size_type getCurrentByteIndex(void) {
        return m_pos == std::string::npos ? m_input.size() : m_pos;
    }
    
protected:

    /* Methods to be overriden */

    /** 
     * Tag open handler.
     * @param tagname the tag name 
     * @param attrs a map of attribute name/value pairs
     */
    virtual void startElement(const std::string& /* nm */,
                              const std::map<std::string, std::string>& /* attrs */) {}
    /** Expatmm compat. */
    virtual void StartElement(const XML_Char *, const XML_Char **) {}

    /**
     * Tag close handler. 
     * You should probably have been accumulating text and stuff since
     * the tag opening.
     * @param tagname the tag name.
     */
    virtual void endElement(const std::string& /* nm */) {}
    /** Expatmm compat */
    virtual void EndElement(const XML_Char * /* nm */) {}

    /**
     * Non-tag data handler.
     * @param data the data.
     */
    virtual void characterData(const std::string& /*data*/) {}
    /** Expatmm compat */
    virtual void CharacterData(const XML_Char *, int) {}

    /** 
     * Return current tag name stack. Deprecated, use m_path.
     * This does not include the current (bottom) tag.
     * Attributes are not kept in there, you'll have to do this yourself.
     * @return a const ref to a vector of tag names.
     */
    virtual const std::vector<std::string>& tagStack() {
        return m_tagstack;
    }

    /** 
     * Current element stack, including the bottom one
     * Each entry includes the attributes and the starting character offset.
     * The stack includes the last element (the one open is called for).
     */
    class StackEl {
    public:
        StackEl(const std::string& nm) : name(nm) {}
        std::string name;
        std::string::size_type start_index{0};
        std::map<std::string,std::string> attributes;
        std::string data; // Derived class usage
    };
    std::vector<StackEl> m_path;

    const std::string& m_input;

private:
    std::string::size_type m_pos{0};
    std::string::size_type m_tagstart{0};
    std::stringstream m_reason;
    std::vector<std::string> m_tagstack;

    void _startelem(const std::string& tagname,
                    const std::map<std::string, std::string>& attrs, bool empty) {
        m_path.emplace_back(tagname);
        StackEl& lastelt = m_path.back();
        lastelt.start_index = m_tagstart;
        lastelt.attributes = attrs;

        startElement(tagname, attrs);

#ifdef PICOXML_EXPAT_STARTELEMENT_COMPAT
        { // Call Expat-compatible StartElement
            auto sz = 2*(attrs.size()+1);
            if (m_vattrs.size() < sz) {
                m_vattrs.resize(sz);
            }
            auto it = m_vattrs.begin();
            for (const auto& attr : attrs) {
                *it++ = attr.first.c_str();
                *it++ = attr.second.c_str();
            }
            *it++ = nullptr;
            *it++ = nullptr;
            StartElement(tagname.c_str(), m_vattrs.data());
        }
#else
            StartElement(tagname.c_str(), nullptr);
#endif
        
        m_tagstack.push_back(tagname);      // Compat
        if (empty) {
            _endelem(tagname);
        }
    }

    void _endelem(const std::string& tagname) {
        m_tagstack.pop_back();
        endElement(tagname);
        EndElement(tagname.c_str());
        m_path.pop_back();
    }

    bool _parse() {
        m_pos = 0;
        m_tagstack.clear();
        m_path.clear();
        m_reason.str("");
        m_reason.clear();
            
        // skip initial whitespace and XML decl. On success, returns with
        // current pos on first tag '<'
        if (!skipDecl()) {
            return false;
        }
        if (nomore()) {
            // empty file
            return true;
        }
        
        for (;;) {
            // Current char is '<' and the next char is not '?'
            //std::cerr << "m_pos " << m_pos << " char " << m_input[m_pos] << "\n";
            // skipComment also processes
            bool wascomment;
            if (!skipComment(wascomment)) {
                return false;
            }
            if (nomore()) {
                if (!m_tagstack.empty()) {
                    m_reason << "EOF hit inside open element " << m_tagstack.back() << '\n';
                    return false;
                }
                return true;
            }
            if (wascomment)
                continue;
            m_tagstart = m_pos;
            m_pos++;
            if (nomore()) {
                m_reason << "EOF within tag";
                return false;
            }

            auto tagstart = m_pos;

            int isendtag = m_input[m_pos] == '/' ? 1 : 0;
            m_pos += isendtag;

            std::map<std::string, std::string> attrs;
            std::string tagname;
            bool emptyel{false};
            if (!parsetag(tagname, attrs, emptyel)) {
                return false;
            }
            if (emptyel && isendtag) {
                m_reason << "Bad tag </xx/> at cpos " << tagstart;
                return false;
            }
                    
            if (isendtag) {
                if (m_tagstack.empty() || tagname != m_tagstack.back()) {
                    m_reason << "Closing not open tag " << tagname << " at cpos " << m_pos;
                    return false;
                }
                _endelem(tagname);
            } else {
                _startelem(tagname, attrs, emptyel);
            }
            if (!_chardata()) {
                return false;
            }
        }
    }

    bool _chardata() {
        std::string::size_type spos = m_pos;
        m_pos = m_input.find("<", m_pos);
        auto epos = m_pos == std::string::npos ? m_input.size() : m_pos;
        if (epos != spos) {
            std::string data{unQuote(spos, epos)};
            if (m_unquoteError) {
                return false;
            }
            if (m_tagstack.empty()) {
                // Whitespace between or after top-level elements is allowed,
                // other plain text outside the root element is not.
                if (data.find_first_not_of(" \t\n\r") != std::string::npos) {
                    m_reason << "Discarding unexpected plain text at cpos " << spos;
                    return false;
                }
                return true;
            }
            characterData(data);
            if (data.size() < INT_MAX)
                CharacterData(data.c_str(), static_cast<int>(data.size()));
        }
        return true;
    }
    
    bool nomore(std::string::size_type sz = 0) const {
        if (sz > m_input.size())
            return true;
        return m_pos == std::string::npos || m_pos >= m_input.size() - sz;
    }
    bool skipWS(const std::string& in, std::string::size_type& pos) {
        if (pos == std::string::npos)
            return false;
        pos = in.find_first_not_of(" \t\n\r", pos);
        return pos != std::string::npos;
    }
    bool skipStr(const std::string& str) {
        if (m_pos == std::string::npos)
            return false;
        m_pos = m_input.find(str, m_pos);
        if (m_pos != std::string::npos)
            m_pos += str.size();
        return m_pos != std::string::npos;
    }
    int peek(std::string::size_type sz = 0) const {
        if (nomore(sz+1))
            return -1;
        return m_input[m_pos + 1 + sz];
    }

    bool skipDecl() {
        for (;;) {
            if (!skipWS(m_input, m_pos)) {
                return true;
            }
            if (m_input[m_pos] != '<') {
                m_reason << "EOF file does not begin with decl/tag: m_pos " <<
                    m_pos << " char [" << m_input[m_pos] << "]\n";
                return false;
            }
            if (peek() == '?') {
                if (!skipStr("?>")) {
                    m_reason << "EOF while looking for end of xml decl";
                    return false;
                }
            } else {
                break;
            }
        }
        return true;
    }

    bool skipComment(bool& wascomment) {
        wascomment = false;
        if (nomore()) {
            return true;
        }
        if (m_input[m_pos] != '<') {
            m_reason << "Internal error: skipComment called with wrong "
                "start: m_pos " << m_pos << " char [" << m_input[m_pos] << "]\n";
            return false;
        }
        if (peek() == '!' && peek(1) == '-' && peek(2) == '-') {
            if (!skipStr("-->")) {
                m_reason << "EOF while looking for end of XML comment";
                return false;
            }
            // Process possible characters until next tag
            wascomment = true;
            return _chardata();
        }
        return true;
    }

    // We get called with the position at the first character of the tag name
    bool parsetag(std::string& tagname, std::map<std::string, std::string>& attrs, bool& emptyel) {
        //std::cerr << "= parsetag: pos " << m_pos << " input [" << m_input[m_pos] << "]\n";
        attrs.clear();

        std::string::size_type epos = m_input.find_first_of(" \t\n\r/>", m_pos);
        if (epos == std::string::npos) {
            m_reason << "Can't compute tag name at cpos " << m_pos;
            return false;
        }

        tagname = m_input.substr(m_pos, epos-m_pos);
        if (tagname.empty()) {
            m_reason << "Empty tag name at cpos " << m_pos;
            return false;
        }
        m_pos = epos;
        // std::cerr << "tag name [" << tagname << "]\n";
        if (!skipWS(m_input, m_pos)) {
            m_reason << "EOF within tag " << tagname << " at cpos " << m_pos;
            return false;
        }
        for (;;) {
            // Pos after tag name or after parsed attribute, whitespace skipped

            // Check for end of tag.
            if (m_input[m_pos] == '/') {
                m_pos++;
                if (nomore()) {
                    m_reason << "EOF within tag " << tagname << " at cpos " << m_pos;
                    return false;
                }
                if (m_input[m_pos] != '>') {
                    m_reason << "Bad closing tag syntax" << tagname << " at cpos " << m_pos;
                    return false;
                }
                emptyel = true;
                m_pos++;
                return true;
            } else if (m_input[m_pos] == '>') {
                emptyel = false;
                m_pos++;
                return true;
            }                

            if (nomore()) {
                m_reason << "EOF inside tag " << tagname << " at cpos " << m_pos;
                return false;
            }
                
            //std::cerr << " pos " << m_pos << " c [" << m_input[m_pos] << "]\n";
            epos = m_input.find_first_of(" \t\n\r=", m_pos);
            if (epos == std::string::npos) {
                m_reason << "Bad attribute syntax at cpos " << m_pos;
                return false;
            }
            std::string attrnm = m_input.substr(m_pos, epos - m_pos);
            if (attrnm.empty()) {
                m_reason << "Empty attribute name ?? at cpos " << m_pos;
                return false;
            }
            m_pos = epos;
            //std::cerr << "attr name [" << attrnm << "] pos now " << m_pos << "\n";

            skipWS(m_input, m_pos);
            if (m_pos == std::string::npos || nomore() || m_input[m_pos] != '=') {
                m_reason <<"Missing equal sign or value at cpos " << m_pos;
                return false;
            }
            m_pos++;
            if (!skipWS(m_input, m_pos)) {
                m_reason << "EOF inside tag " << tagname << " at cpos " << m_pos;
                return false;
            }
            char qc{0};
            if (m_input[m_pos] != '"' && m_input[m_pos] != '\'') {
                m_reason << "Missing quote or value at cpos " << m_pos;
                return false;
            }
            //std::cerr << "Found quote at pos " << m_pos << "\n";
            qc = m_input[m_pos];
            m_pos++;
            epos = m_input.find_first_of(qc, m_pos);
            if (epos == std::string::npos) {
                m_reason << "Missing closing quote at cpos " << m_pos;
                return false;
            }
            if (attrs.find(attrnm) != attrs.end()) {
                m_reason << "Duplicate attribute " << attrnm << " in tag " << tagname;
                return false;
            }
            attrs[attrnm] = unQuote(m_pos, epos);
            if (m_unquoteError) {
                return false;
            }
            //std::cerr << "attr value [" << attrs[attrnm] << "]\n";
            m_pos = epos;
            if (nomore()) {
                m_reason << "EOF within tag " << tagname << " at cpos " << m_pos;
                return false;
            }
            m_pos++;
            if (!skipWS(m_input, m_pos)) {
                m_reason << "EOF within tag " << tagname << " at cpos " << m_pos;
                return false;
            }
        }
    }

    // Unquote inside attribute value or character data.
    // @param sbeg points to the first character.
    // @param send points to the first character after the data to process.
    std::string unQuote(std::string::size_type sbeg, std::string::size_type send) {
        static const std::string e_quot{"quot"};
        static const std::string e_amp{"amp"};
        static const std::string e_apos{"apos"};
        static const std::string e_lt{"lt"};
        static const std::string e_gt{"gt"};
        static const std::string e_nl{"#10"};
        static const std::string e_cr{"#13"};

        //std::cerr << "unQUote: sbeg " << sbeg << " send " << send << '\n';
        std::string out;
        m_unquoteError = false;
        if (send < sbeg || send > m_input.size()) {
            m_unquoteError = true;
            return out;
        }
        out.reserve(send - sbeg);
        while (sbeg < send) {
            if (m_input[sbeg] != '&') {
                out += m_input[sbeg++];
                continue;
            }
            // Position: m_pos minus the string size (including 2 quotes) plus position inside s
            auto entstart = sbeg;
            ++sbeg;
            std::string code;
            while (sbeg < send && m_input[sbeg] != ';') {
                code += m_input[sbeg++];
            }
            if (sbeg == send) {
                // Unexpected
                m_reason << "End of quoted string, inside entity name at cpos " << entstart;
                m_unquoteError = true;
                out.clear();
                break;
            }
            ++sbeg;
            if (code == e_quot) {
                out += '"';
            } else if (code == e_amp) {
                out += '&';
            } else if (code == e_apos) {
                out += '\'';
            } else if (code == e_lt) {
                out += '<';
            } else if (code == e_gt) {
                out += '>';
            } else if (code == e_nl) {
                out += '\n';
            } else if (code == e_cr) {
                out += '\r';
            } else {
                out += '&' + code + ';';
            }
                       
        }
        return out;
    }

    std::vector<const char *> m_vattrs;
    bool m_unquoteError{false};
};
#endif /* PICOXML_H_INCLUDED */
