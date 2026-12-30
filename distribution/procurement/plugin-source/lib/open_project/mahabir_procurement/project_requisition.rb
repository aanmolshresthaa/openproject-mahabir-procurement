# frozen_string_literal: true

require "zip"
require "nokogiri"

module OpenProject
  module MahabirProcurement
    class ProjectRequisition
      class GenerationError < StandardError; end

      TEMPLATE = File.join(__dir__, "project_requisition.docx")
      MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
      NS = { "w" => "http://schemas.openxmlformats.org/wordprocessingml/2006/main" }.freeze
      ROLES = { "requester" => "requested", "reviewer" => "verified", "final_approver" => "approved" }.freeze
      # The storekeeper records availability after receiving the editable Word form.
      MANUAL_FIELDS = ["availability in store", "availability in store (yes/no)", "stock",
                       "deadline", "deadline for item"].freeze

      def initialize(package, request_id, attempt)
        @package = package
        @request_id = request_id
        @attempt = attempt
      end

      def attachment
        @project = @package.project
        @snapshot = @attempt.fetch("snapshot")
        raise GenerationError unless @snapshot.fetch("schema_version") == 1
        @revision = @attempt.fetch("revision_number")
        @signoffs = @attempt.fetch("signoffs")
        @submitted = @signoffs.find { |person| person["stage"] == "requester" }.fetch("date")
        @items = @snapshot.fetch("items")
        raise GenerationError if @items.empty?
        @reference = reference
        @heading = [@project.name, @snapshot["title"].presence || @items.first.fetch("description")].map(&:squish).join(" — ")
        { reference: @reference, heading: @heading, project: @project.name, count: @items.size,
          filename: "#{@reference.tr('/', '-')}-rev#{@revision}.docx", bytes: build_document }
      rescue StandardError => error
        raise GenerationError, "Requisition preparation failed (#{error.class})"
      end

      private

      # Keep an explicitly assigned form number. Otherwise use the native
      # request ID (stable on retries) and the Nepali fiscal year.
      def reference
        existing = @snapshot["title"].to_s[/\bPRQ-\d{4}\/\d{3}-\d+\b/i]
        return existing.upcase if existing

        return "PR-#{@request_id}" unless @submitted.match?(%r{\A\d{4}/\d{2}/\d{2}\z})

        year, month = @submitted.split("/").map(&:to_i)
        year -= 1 if month < 4
        format("PRQ-%04d/%03d-%03d", year, (year + 1) % 1000, @request_id)
      end

      def project_fields
        code = @project.name[/\A[Rr]\d+\b/] || @project.identifier[/\A[Rr]\d+\b/]
        title = @project.name.sub(/\A[Rr]\d+\b[\s:–—-]*/, "").presence || @project.name
        fields = @project.respond_to?(:custom_field_values) ? @project.custom_field_values : []
        location = fields.find { |field| field.custom_field.name.casecmp?("Project location") }
        { "reference" => @reference, "date" => @submitted, "project" => title,
          "number" => code&.upcase || @project.identifier, "location" => Array(location&.value).join(", ") }
      end

      def item_fields(item, position)
        quantity = item.fetch("quantity").to_s.sub(/(\.\d*?)0+\z/, '\\1').delete_suffix(".")
        fields = { "serial" => "#{position}.", "boq" => "", "description" => item.fetch("description"),
                   "quantity" => "#{quantity} #{item.fetch('unit')}" }
        remarks = item["note"].to_s.lines.filter_map do |line|
          label, separator, content = line.partition(":")
          next line.strip.presence if separator.empty?

          key = label.strip.downcase
          next if MANUAL_FIELDS.include?(key)
          if ["boq", "boq no."].include?(key) && fields["boq"].blank?
            fields["boq"] = content.strip
            next
          end

          %w[remarks remark].include?(key) ? content.strip.presence : line.strip.presence
        end
        fields.merge("remarks" => remarks.join("\n"))
      end

      def approval_rows(table)
        users = User.where(id: @signoffs.pluck("user_id").uniq).index_by(&:id)
        ROLES.each do |stage, role|
          original = table.at_xpath(".//w:tr[.//w:t[text()='{{#{role}_name}}']]", NS)
          people = @signoffs.select { |person| person["stage"] == stage }
          raise GenerationError, "Incomplete approval record" if people.empty?

          people.each do |person|
            row = original.dup(1)
            id = person.fetch("user_id")
            replace_fields(row, { "#{role}_name" => users[id]&.name || "User ##{id}",
                                  "#{role}_date" => person.fetch("date") })
            original.add_previous_sibling(row)
          end
          original.remove
        end
        # Keep the whole sign-off block together for the usual three actors.
        table.xpath("./w:tr[last()]//w:keepNext", NS).remove
      end

      def replace_fields(node, fields)
        node.xpath(".//w:t", NS).each do |element|
          key = element.text[/\A\{\{([a-z_]+)\}\}\z/, 1]
          next unless key

          # Assign text nodes so request content cannot inject Word XML.
          parts = fields.fetch(key).to_s.gsub(/[^\u0009\u000A\u000D\u0020-\uD7FF\uE000-\uFFFD\u{10000}-\u{10FFFF}]/u, "").split(/\r?\n/, -1)
          element.content = parts.shift.to_s
          parts.each do |line|
            element = element.add_next_sibling(Nokogiri::XML::Node.new("br", element.document))
            element.namespace = node.namespace
            text = Nokogiri::XML::Node.new("t", element.document)
            text.namespace = node.namespace
            text.content = line
            element.add_next_sibling(text)
            element = text
          end
        end
      end

      def populate(xml)
        doc = Nokogiri::XML(xml) { |options| options.strict.nonet }
        metadata, items, approvals = doc.xpath("/w:document/w:body/w:tbl", NS).to_a
        replace_fields(metadata, project_fields)
        prototype = items.at_xpath("./w:tr[last()]", NS)
        @items.each.with_index(1) do |item, position|
          row = prototype.dup(1)
          replace_fields(row, item_fields(item, position))
          prototype.add_previous_sibling(row)
        end
        prototype.remove
        approval_rows(approvals)
        doc.to_xml
      end

      def build_document
        Zip::File.open(TEMPLATE) do |source|
          Zip::OutputStream.write_buffer do |output|
            source.each do |entry|
              body = entry.get_input_stream.read
              output.put_next_entry(entry.name)
              output.write(entry.name == "word/document.xml" ? populate(body) : body)
            end
          end.string
        end
      end
    end
  end
end
